from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


# 使用 SQLite 作为示例，生产环境可用 PostgreSQL
SQLALCHEMY_DATABASE_URL = "sqlite:///data/memory.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, 
    connect_args={"check_same_thread": False}  # 仅用于SQLite
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# def get_db():
#     db = SessionLocal()
#     try:
#         yield db
#     finally:
#         db.close()