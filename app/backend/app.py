from cod_app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(port=8200, debug=True)
