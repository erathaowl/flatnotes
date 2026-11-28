"""Command-line entry point for the installed flatnotes application."""

import argparse
import os

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the flatnotes web server.")
    parser.add_argument(
        "--host", default=os.getenv("FLATNOTES_HOST", "127.0.0.1")
    )
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("FLATNOTES_PORT", "8080"))
    )
    parser.add_argument(
        "--forwarded-allow-ips",
        default=os.getenv("FLATNOTES_FORWARDED_ALLOW_IPS", "127.0.0.1"),
        help="Trusted reverse proxy addresses for forwarded headers.",
    )
    parser.add_argument(
        "--recover-admin", metavar="USERNAME",
        help="Reset an administrator's password and MFA using local server access.",
    )
    args = parser.parse_args()
    if args.recover_admin:
        from flatnotes.helpers import get_env
        from flatnotes.users import UserStore
        from pathlib import Path

        data_path = get_env("FLATNOTES_PATH", mandatory=True)
        if not (Path(data_path) / ".flatnotes-users.db").is_file():
            parser.error("The data directory has no initialized accounts")
        users = UserStore(data_path,
                          get_env("FLATNOTES_SECRET_KEY", mandatory=True))
        user = users.get_by_username(args.recover_admin)
        if not user or user["role"] != "admin":
            parser.error("The requested administrator does not exist")
        users.update(user["id"], enabled=True)
        _, password = users.reset_password(user["id"], recover=True)
        print(f"Temporary password (expires in 24 hours): {password}")
        print("Previous sessions and authentication factors have been revoked.")
        return
    uvicorn.run(
        "flatnotes.main:app",
        host=args.host,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips=args.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
