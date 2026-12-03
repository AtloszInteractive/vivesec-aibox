"""Take the adapters' own company profiles into the folder they share (R-K7).

    python3 company_migrate.py <shared folder> <name>=<own profile folder> ...

The Spark installer runs it on the host before it starts the adapters with
ADAPTER_COMPANY_DIR. The first source is the first instance's (the Matrix):
into an empty shared folder it comes as it is; every later one is added
(company_profile.CompanyProfile.merge_from), so nothing is lost and what the
first one says stays in effect. A source already taken with the same content
is skipped, so a rerun changes nothing; the source folders are not touched.
One line per source on stdout; exit 1 when a profile cannot be read.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import company_profile  # noqa: E402


def main(argv):
    if len(argv) < 2 or any("=" not in arg for arg in argv[1:]):
        sys.stderr.write(__doc__)
        return 2
    shared = company_profile.CompanyProfile(None, argv[0])
    failed = False
    for arg in argv[1:]:
        name, _, folder = arg.partition("=")
        try:
            result = shared.merge_from(folder, name)
        except (OSError, company_profile.ProfileInvalid) as e:
            print("%s: not taken: %s" % (name, e))
            failed = True
            continue
        if result is None:
            print("%s: nothing new" % name)
        else:
            print("%(source)s: %(added)d facts taken (%(drafts)d as drafts), "
                  "%(skipped)d already there" % result)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
