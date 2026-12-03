-- Runs once when the database volume is first created.
-- Tables, the HNSW index and the vector(384) column are created by the API at startup (app/db.py).
CREATE EXTENSION IF NOT EXISTS vector;
