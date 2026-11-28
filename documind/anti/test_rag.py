"""Manual rag smoke check."""


def main():
    from documind.anti.rag.rag_chain import ask

    print(ask("이 문서의 핵심 내용은 뭐야?"))


if __name__ == "__main__":
    main()
