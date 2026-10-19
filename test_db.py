import os
import psycopg2
from dotenv import load_dotenv

load_dotenv(override=True)

print("HOST:", os.getenv("DB_HOST"))
print("PORT:", os.getenv("DB_PORT"))
print("DATABASE:", os.getenv("DB_NAME"))
print("USER:", os.getenv("DB_USER"))

try:
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        sslmode="require",
        connect_timeout=10
    )

    cur = conn.cursor()
    cur.execute("SELECT 1;")

    print("SUCCESS:", cur.fetchone())

    cur.close()
    conn.close()

except Exception as e:
    print("ERROR:")
    print(e)