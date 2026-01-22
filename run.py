from vista_watch import create_app


if __name__ == "__main__":
    import os

    from dotenv import load_dotenv

    load_dotenv()

    app = create_app()

    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=True)
