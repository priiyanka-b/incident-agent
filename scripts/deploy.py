import sys

from incident_agent.environment import deploy_version
from incident_agent.ledger import record_change


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/deploy.py <version>")
    version = sys.argv[1]

    deploy_version(version)
    record_change("checkout", "deploy", f"version {version}")
    print(f"deployed checkout {version}")


if __name__ == "__main__":
    main()