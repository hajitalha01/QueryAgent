
from sqlalchemy import text
from app.db.session import engine

try:
    with engine.connect() as connection:
        result = connection.execute(text("SELECT version()"))
        print("Database connected successfully!")
        print(result.scalar())

except Exception as error:
    print("Database connection failed!")
    # Do not print raw exception text: it can contain connection URLs or
    # credentials from the application database configuration.
    print(f"Error type: {type(error).__name__}")
