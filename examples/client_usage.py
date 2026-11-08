"""Read-only client example; configure the environment described in QUICKSTART.md."""

from protea import ProteaClient


def main():
    client = ProteaClient.from_env()
    print(client.status())
    print(client.recall(query="previous design limitations", top_k=3))


if __name__ == "__main__":
    main()
