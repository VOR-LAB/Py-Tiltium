import json
import logging
import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import ClassVar

from PySide6.QtCore import QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication

from controller.main_controller import UIController
from core.protocol import jog_command, jog_time
from core.states import ConnectionState as CState
from core.states import QueueState as QS
from params import DEG_PER_DIST, PRESETS_DIR

logger = logging.getLogger(__name__)

_SAFE_PRESET_NAME = re.compile(r"^[\w \-]+$")


class CommandKind(Enum):
    GCODE = auto()
    PAUSE = auto()


@dataclass
class QueueCommand:
    kind: CommandKind
    payload: tuple[str, float] | float  # [str, float] for GCODE, float seconds for PAUSE
    angle: float | None = None  # degrees, only set for GCODE jog commands
    angle_rate: float | None = None  # degrees/sec, only set for GCODE jog commands


class QueueController(UIController):
    """An extension of `UIController` which handles queuing multiple commands
    before executing them on the grbrHAL controller. Includes non-GCode
    commands which get handled by the python code instead."""

    _TRANSITIONS: ClassVar[dict[QS, set[QS]]] = {
        QS.IDLE: {QS.IDLE, QS.RUNNING, QS.DISCONNECTED, QS.UNKNOWN_ERROR},
        QS.RUNNING: {QS.IDLE, QS.CANCELLED, QS.UNKNOWN_ERROR},
        QS.CANCELLED: {QS.IDLE, QS.DISCONNECTED, QS.UNKNOWN_ERROR},
        QS.DISCONNECTED: {QS.IDLE, QS.UNKNOWN_ERROR},
        QS.UNKNOWN_ERROR: set(),
    }

    queue_state_changed = Signal(QS)
    """Emitted when a state transition has occurred."""

    current_queue = Signal(str)
    """Emitted whenever the current queue changes."""

    current_command_changed = Signal(object)

    def __init__(self, parent=None, deg_per_dist: float = DEG_PER_DIST):
        super().__init__(parent, deg_per_dist=deg_per_dist)

        self._state = QS.DISCONNECTED
        self._current_command: QueueCommand | None = None
        self._queue: list[QueueCommand] = []
        self._queue_timer = QTimer(self)
        self._queue_timer.setSingleShot(True)
        self._queue_timer.timeout.connect(self.req_status)
        self._connection.status_received.connect(self._insure_idle)
        self.conn_state_changed.connect(self._on_conn_state_changed)

    def _transition(self, new_state: QS) -> bool:
        """Attempt to move to new_state.

        Returns:
            True if the transition was applied, False if it was illegal.
        """
        if new_state not in self._TRANSITIONS[self._state]:
            return False
        if new_state == self._state:
            return True
        self._state = new_state
        self.queue_state_changed.emit(new_state)
        logger.info("`QueueController`: State changed to %s", self._state)
        return True

    def req_jog_line(self, axis, dist, rate):
        angle = dist  # original value, before unit conversion
        angle_rate = rate  # original value, before unit conversion

        dist /= self._deg_per_dist
        rate /= self._deg_per_dist
        rate *= 60.0
        if self._state is QS.IDLE:
            self._queue.append(
                QueueCommand(
                    CommandKind.GCODE,
                    (jog_command(axis, dist, rate), jog_time(axis, dist, rate)),
                    angle=angle,
                    angle_rate=angle_rate,
                )
            )
            self._emit_current_queue()
        else:
            logger.warning("`QueueController`: Tried queuing while not idle.")

    def req_pause(self, dur: float):
        if self._state is QS.IDLE:
            self._queue.append(QueueCommand(CommandKind.PAUSE, dur))
            self._emit_current_queue()
        else:
            logger.warning("`QueueController`: Tried queuing while not idle.")

    def _validate_preset_name(self, name: str) -> None:
        if not _SAFE_PRESET_NAME.fullmatch(name):
            raise ValueError(f"unsafe preset name: {name!r}")

    def req_save_preset(self, name: str) -> None:
        self._validate_preset_name(name)
        if self._state is not QS.IDLE:
            logger.warning("`QueueController`: Tried saving a preset while not idle.")
            return
        PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        data = [
            {
                "kind": cmd.kind.name,
                "payload": cmd.payload,
                "angle": cmd.angle,
                "angle_rate": cmd.angle_rate,
            }
            for cmd in self._queue
        ]
        (PRESETS_DIR / f"{name}.json").write_text(json.dumps(data))

    def req_delete_preset(self, name: str) -> None:
        self._validate_preset_name(name)
        if self._state is not QS.IDLE:
            logger.warning("`QueueController`: Tried deleting a preset while not idle.")
            return
        (PRESETS_DIR / f"{name}.json").unlink(missing_ok=True)

    def req_load_preset(self, name: str) -> None:
        self._validate_preset_name(name)
        if self._state is not QS.IDLE:
            logger.warning("`QueueController`: Tried loading a preset while not idle.")
            return
        data = json.loads((PRESETS_DIR / f"{name}.json").read_text())
        self._queue = [
            QueueCommand(
                CommandKind[item["kind"]],
                tuple(item["payload"])
                if item["kind"] == CommandKind.GCODE.name
                else item["payload"],
                angle=item["angle"],
                angle_rate=item["angle_rate"],
            )
            for item in data
        ]
        self._emit_current_queue()

    def list_presets(self) -> list[str]:
        """Return the names of presets currently saved under PRESETS_DIR, for
        populating a "load preset" dropdown."""
        if not PRESETS_DIR.is_dir():
            return []
        return sorted(p.stem for p in PRESETS_DIR.glob("*.json"))

    def clear(self):
        """Discard the queue without running it."""
        if self._state in {QS.IDLE, QS.DISCONNECTED}:
            self._queue.clear()
            self._queue_timer.stop()
            self._emit_current_queue()
        else:
            logger.warning(f"`QueueController`: Cannot clear, state: {self._state}")

    def _emit_current_queue(self):
        """Format the current command and remaining queue as one string
        and emit it via `current_queue`."""
        lines = []
        if self._current_command is not None:
            lines.append(f"> {self._describe(self._current_command)}")
        lines.extend(f"  {self._describe(cmd)}" for cmd in self._queue)
        self.current_queue.emit("\n".join(lines) if lines else "(queue empty)")

    def _describe(self, cmd: QueueCommand) -> str:
        """Render a single QueueCommand as one human-readable line."""
        match cmd.kind:
            case CommandKind.GCODE:
                assert isinstance(cmd.payload, tuple)
                _, t = cmd.payload
                return (
                    f"{cmd.angle:.3f}\u00b0 @ {cmd.angle_rate:.3f}\u00b0/s  "
                    f"({t:.2f}s + 0.5s(slack))"
                )
            case CommandKind.PAUSE:
                return f"PAUSE {cmd.payload:.2f}s"

    def start(self):
        """Begin executing the queue in order."""
        if self._conn_state is not CState.CONNECTED:
            logger.warning("`QueueController`: Cannot start, not connected.")
            return
        if self._transition(QS.RUNNING):
            self._advance()
        else:
            match self._state:
                case QS.RUNNING:
                    logger.warning("`QueueController`: Queue is already running.")
                case QS.DISCONNECTED:
                    logger.warning("`QueueController`: Cannot start, not connected.")
                case QS.CANCELLED:
                    logger.warning("`QueueController`: Cancelled queue must be acknowledged.")
                case QS.UNKNOWN_ERROR:
                    logger.error("`QueueController`: Currently in an Unknown state.")

    def _advance(self):
        """Called when the current step has finished execution."""
        if self._state is QS.RUNNING:
            if not self._queue:
                if self._transition(QS.IDLE):
                    self._current_command = None
                    self.current_command_changed.emit(None)

                    self._emit_current_queue()
                    return
                elif self._transition(QS.UNKNOWN_ERROR):
                    logger.error("`QueueController`: I have no clue what may have caused this...")
                    self._current_command = None
                    self.current_command_changed.emit(None)

                    self._emit_current_queue()
                    return

            self._current_command = self._queue.pop(0)
            self.current_command_changed.emit(self._current_command)

            payload = self._current_command.payload

            match self._current_command.kind:
                case CommandKind.GCODE:
                    assert isinstance(payload, tuple)
                    line, t = payload
                    self._connection.send_line(line)
                    self._queue_timer.start(int((t + 0.5) * 1000))
                case CommandKind.PAUSE:
                    assert isinstance(payload, float)
                    self._queue_timer.start(int(payload * 1000))

            self._emit_current_queue()

    @Slot(dict)
    def _insure_idle(self, status):
        if self._state == QS.RUNNING and not self._queue_timer.isActive():
            state = status["state"]
            if state == "Idle":
                self._advance()
            elif state == "Jog":
                logger.error(
                    f"`QueueController`: My disappointment is immeasurable and my day is "
                    f"ruined: still jogging past deadline, state: {state}"
                )
                self.req_jog_cancel()
            else:
                logger.error(
                    f"`QueueController`: unexpected state during jog wait, panicking: {state}"
                )
                self.req_jog_cancel()
                app = QApplication.instance()
                assert app is not None
                app.exit(1)

    @Slot(CState)
    def _on_conn_state_changed(self, state):
        if self._state is QS.RUNNING and state is not CState.CONNECTED:
            logger.warning("`QueueController`: Connection lost, cancelling.")
            self.req_jog_cancel()
        elif self._state is QS.IDLE and state is not CState.CONNECTED:
            self._transition(QS.DISCONNECTED)
        elif self._state is QS.DISCONNECTED and state is CState.CONNECTED:
            self._transition(QS.IDLE)

    def req_jog_cancel(self):
        if self._transition(QS.CANCELLED):
            super().req_jog_cancel()
            self._queue.clear()
            self._queue_timer.stop()
            if self._current_command is not None:
                self._current_command = None
                self.current_command_changed.emit(None)
            self._emit_current_queue()
            self._transition(QS.IDLE if self._conn_state is CState.CONNECTED else QS.DISCONNECTED)
        else:
            match self._state:
                case QS.DISCONNECTED:
                    logger.warning("`QueueController`: Not connected, nothing to cancel.")
                case QS.CANCELLED:
                    logger.warning("`QueueController`: Already cancelled, reset instead.")
                case QS.IDLE:
                    logger.warning("`QueueController`: Already idle, use clear instead.")
                case QS.UNKNOWN_ERROR:
                    logger.warning("`QueueController`: An unknown error has occured...")
