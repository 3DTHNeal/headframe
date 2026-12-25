"""What this tool is called, in the one place that says so.

Everything that would otherwise repeat the name reads it from here: the environment variable and pointer file that
name the workspace, the port the dashboard listens on, and the database's file name. A new
project made from the template gets this file rewritten, and a test holds the rest of the repository to these values.
"""

# The name people read.
NAME = "Headframe"
# The name programs use: the package, the command and the start of each file name below.
SLUG = "headframe"
# Names the workspace for one run. It wins over the pointer file.
HOME_VARIABLE = "HEADFRAME_HOME"
# A file in the clone, never committed, whose first line names the workspace.
HOME_POINTER = ".headframe-home"
# The file that makes a folder a workspace.
CONFIG = "workspace.toml"
# The database, in the workspace's data/ folder.
DATABASE = "headframe.db"
# Where the dashboard listens, on this computer only.
PORT = 8790
