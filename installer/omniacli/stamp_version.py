"""Write the version OmniaCLI gives a recipe build into _version.py.

    stamp_version.py <_version.py> <version>

Only the copy a recipe builds is changed (build_recipe.bat): the line
VERSION = "..." must be there exactly once, as installer/version.sh reads it.
"""
import re
import sys

LINE = re.compile(r'^VERSION = "[^"]*"$', re.MULTILINE)
GIVEN = re.compile(r"\d{4}\.1\.\d{1,5}")


def main(argv):
    if len(argv) != 3 or not GIVEN.fullmatch(argv[2]):
        sys.stderr.write("usage: stamp_version.py <_version.py> <year>.1.<n>\n")
        return 2
    path, version = argv[1], argv[2]
    with open(path, encoding="utf-8", newline="") as stream:
        text = stream.read()
    text, found = LINE.subn('VERSION = "%s"' % version, text)
    if found != 1:
        sys.stderr.write("ERROR: %s holds %d VERSION lines, not one\n" % (path, found))
        return 1
    with open(path, "w", encoding="utf-8", newline="") as stream:
        stream.write(text)
    sys.stdout.write("%s: VERSION = %s\n" % (path, version))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
