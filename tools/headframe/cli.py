"""The command line. Each command is a function taking the parsed arguments and returning an exit status."""
import argparse
import sys
import tomllib
from pathlib import Path

from . import __version__, identity, workspace


def cmd_where(args: argparse.Namespace) -> int:
    """Say which workspace is in use and what named it."""
    found = workspace.find()
    print(found.root)
    if found.is_example and not found.origin:
        print(f"This is the example that ships with {identity.NAME}. Nothing names a workspace of your own: set "
              f"{identity.HOME_VARIABLE}, or run `{identity.SLUG} init <folder> --use`.", file=sys.stderr)
    elif found.origin:
        print(f"Named by {found.origin}.", file=sys.stderr)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    """Make a new workspace, and with --use point this clone at it."""
    made = workspace.create(Path(args.folder), args.name or "")
    print(f"Made a workspace at {made.root}")
    if args.use:
        pointer = workspace.point_at(made.root)
        print(f"{pointer.name} now names it, so every command here uses it.")
    else:
        print(f"To use it, set {identity.HOME_VARIABLE} to that path, or run this again on a new folder with --use.")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Run the dashboard in this window."""
    from . import server

    server.serve(_port(args))
    return 0


def _port(args: argparse.Namespace) -> int:
    """The port given, else the one under [dashboard] in the workspace's settings."""
    from . import launch

    if args.port is not None:
        return int(args.port)
    found = workspace.find()
    try:
        return launch.dashboard_port(found.config())
    except tomllib.TOMLDecodeError as problem:
        raise SystemExit(f"{found.config_path} can't be read: {problem}. Fix that line, or give the port with --port.") from None


def port_number(text: str) -> int:
    """A port as given on the command line."""
    if not text.isdecimal() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"{text} isn't a whole number from 1 to 65535")
    return int(text)


def cmd_open(args: argparse.Namespace) -> int:
    """Open the dashboard in the browser, starting it in the background if it isn't running."""
    from . import launch, server

    launch.open_dashboard(_port(args), server.serve)
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    from . import launch

    print(launch.stop_dashboard(_port(args)))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Say whether this computer and workspace are ready, and what to do about each thing that isn't."""
    from . import doctor

    found = doctor.run()
    for each in found:
        print(f"[{each.state:>4}] {each.label}: {each.detail}")
        if each.fix:
            print(f"       {each.fix}")
    return doctor.exit_code(found)


def cmd_backup(args: argparse.Namespace) -> int:
    """Copy the database into data/backups, list the copies, or put one back."""
    from . import backup

    found = workspace.find()
    try:
        if args.list:
            for copy in backup.copies(found):
                print(f"{copy['name']}  {copy['bytes']:>10} bytes  {copy['kind'] or 'yours'}")
            return 0
        if args.restore:
            done = backup.restore(found, args.restore)
            kept = done["saved_first"]["name"] if done["saved_first"] else done["set_aside"]
            print(f"Put back {done['restored']}." + (f" What it replaced is kept as {kept}." if kept else ""))
            return 0
        print(f"Made {backup.make(found)['name']}.")
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


def cmd_task(args: argparse.Namespace) -> int:
    """The worker a background task runs in. Started by the dashboard, not by hand."""
    from contextlib import closing

    from . import store, tabs, tasks

    tabs.modules()  # Each tab registers its kinds of task.
    with closing(store.connect(workspace.find())) as conn:
        return 0 if tasks.run(conn, args.id) else 1


def cmd_key(args: argparse.Namespace) -> int:
    """Print the dashboard's link with its key, for another browser, or make a new key with --new."""
    from . import dashkey, launch

    if args.new:
        dashkey.new()
        print("Made a new key. Every browser that held the old one needs this link again.", file=sys.stderr)
    print(dashkey.link(launch.url(_port(args))))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=identity.SLUG, description=f"{identity.NAME} command line.")
    parser.add_argument("--version", action="version", version=f"{identity.SLUG} {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")

    where = commands.add_parser("where", help="print the workspace in use")
    where.set_defaults(run=cmd_where)

    init = commands.add_parser("init", help="make a new workspace")
    init.add_argument("folder", help="a new or empty folder outside the code repository")
    init.add_argument("--name", help="what to call it; the folder's name if left out")
    init.add_argument("--use", action="store_true", help=f"write {identity.HOME_POINTER} so this clone uses it")
    init.set_defaults(run=cmd_init)

    serve = commands.add_parser("serve", help="run the dashboard in this window")
    serve.add_argument("--port", type=port_number, help=f"the port to listen on (default {identity.PORT}, or [dashboard] port)")
    serve.set_defaults(run=cmd_serve)

    opened = commands.add_parser("open", help="open the dashboard in the browser, starting it if it isn't running")
    opened.add_argument("--port", type=port_number, help="the dashboard's port")
    opened.set_defaults(run=cmd_open)

    stop = commands.add_parser("stop", help="stop the dashboard running in the background")
    stop.add_argument("--port", type=port_number, help="the dashboard's port")
    stop.set_defaults(run=cmd_stop)

    doctor = commands.add_parser("doctor", help="check this computer and workspace are ready")
    doctor.set_defaults(run=cmd_doctor)

    backup = commands.add_parser("backup", help="copy the database into data/backups")
    backup.add_argument("--list", action="store_true", help="list the copies instead")
    backup.add_argument("--restore", metavar="NAME", help="put that copy back, after copying the database as it is")
    backup.set_defaults(run=cmd_backup)

    task = commands.add_parser("task")  # The background worker: left out of --help.
    task.add_argument("id", type=int)
    task.set_defaults(run=cmd_task)

    key = commands.add_parser("key", help="print the dashboard's link with its key, for another browser")
    key.add_argument("--port", type=port_number, help="the dashboard's port")
    key.add_argument("--new", action="store_true", help="make a new key, so every browser needs the link again")
    key.set_defaults(run=cmd_key)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return int(args.run(args))
    except workspace.WorkspaceError as problem:
        print(problem, file=sys.stderr)
        return 1
