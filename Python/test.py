import psycopg2

DB_CONFIG = {
"host": "localhost",
"database": "finance_analyzer",
"user": "postgres",
"password": "evbYwdacAy3fn05z",
"port": "5432"
}

conn = psycopg2.connect(**DB_CONFIG)

print("Connexion OK")