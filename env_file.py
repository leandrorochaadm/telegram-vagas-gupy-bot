"""Load a KEY=value file into the process environment."""
import os
import tempfile


def load_env_file(path: str) -> None:
    """Set variables from a KEY=value file without overriding existing ones; a missing file is ignored."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip())


def set_env_value(path: str, key: str, value: str) -> None:
    """Write KEY=value into the file, replacing the line that sets KEY or appending one.

    Other lines are kept as they are. The new content goes to a temporary file in the same
    folder that then replaces the original, so a crash never leaves the file half written,
    and the file keeps its permissions.
    """
    with open(path) as f:
        lines = f.read().splitlines()
    new_line = f"{key}={value}"
    replaced = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#") and "=" in stripped and stripped.split("=", 1)[0].strip() == key:
            lines[i] = new_line
            replaced = True
    if not replaced:
        lines.append(new_line)
    mode = os.stat(path).st_mode & 0o777
    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".env-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise
