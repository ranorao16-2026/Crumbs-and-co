"""Usage: python manage.py set-admin USERNAME   (asks for the new password; creates or resets that admin)"""
import getpass
import sys

import db
import security


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "set-admin":
        print(__doc__)
        return
    pw = getpass.getpass("New password (at least 8 characters): ")
    if len(pw) < 8 or pw != getpass.getpass("Repeat password: "):
        print("Passwords must match and be at least 8 characters.")
        return
    db.init_schema()
    with db.db() as con:
        con.execute("insert into admins(username,pw_hash) values(?,?) "
                    "on conflict(username) do update set pw_hash=excluded.pw_hash", (sys.argv[2], security.hash_password(pw)))
    print("Admin saved.")


if __name__ == "__main__":
    main()
