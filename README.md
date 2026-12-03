# Py-Tiltium
Py-Tiltium is Python based code that interfaces with a BSMCEO4U-PP breakout
board flashed with grblHAL firmware. It is used by the Vestibular and Ocular
Motor Research Laboratory to control a chair which tilts people for torsional
eye rotation experimentation and data collection.

# How to Run GUI
To run the GUI you must first clone this repository and check out the
`feat/new-command-queue` branch. After that, there are a few commands to
execute before you can run Py-Tiltium. Since this might not be the first time
you are reading this repository, there is another set of instructions for an
existing local copy. Please read through both to understand how the application
works, but only execute ONE set of commands.

## If this is the first time cloning the repo
Run the following commands in order:

```bash
git clone https://github.com/VOR-LAB/Py-Tiltium.git
# Clones the GitHub repository into the current working directory.
```

```bash
cd Py-Tiltium
# Moves into the cloned repository.
```

```bash
git checkout feat/new-command-queue
# Checks out the branch the main code is currently running on.
```

```bash
python3 -m venv .venv
# Creates a virtual environment for all the packages the code will be using.
```

```bash
source .venv/bin/activate
# Activates the virtual environment.
```

```bash
pip install -e .
# Installs the packages listed as requirements, which the code will be using.
```

```bash
cd src
# Moves into the src directory. The app must be launched from here.
```

```bash
python -m ui.queue_window
# Runs Python and opens the command queue window.
```

## If the repo already exists locally
Run the following commands in order, starting from the repository root:

```bash
source .venv/bin/activate
```

```bash
cd src
```

```bash
python -m ui.queue_window
```

## Updating and missing packages
The commands above assume that all packages are already installed in the
virtual environment and that your local copy is up to date with the origin
(meaning there have been no further updates to the code). If this is not the
case, run the following commands in order from the repository root:

```bash
git checkout feat/new-command-queue
```

```bash
git pull
```

```bash
source .venv/bin/activate
```

```bash
pip install -e .
```

This updates the repository and resolves any missing package issues. Then
continue with the commands above, starting with `cd src`.
