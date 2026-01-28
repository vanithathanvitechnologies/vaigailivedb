import aiomysql
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
import configparser

# Global pool variable
DB_POOL = None

async def init_db_pool():
    """Initialize the MySQL connection pool"""
    global DB_POOL
    if DB_POOL is None:
        config = configparser.ConfigParser()
        config.read("config.cfg")
        DB_CONFIG = config['database']

        DB_POOL = await aiomysql.create_pool(
            host=DB_CONFIG['host'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            db=DB_CONFIG['db'],
            cursorclass=aiomysql.DictCursor,
            minsize=10,
            maxsize=50,
            autocommit=True
        )
        print("✅ MySQL connection pool initialized.")

async def close_db_pool():
    """Close the MySQL connection pool"""
    global DB_POOL
    if DB_POOL:
        DB_POOL.close()
        await DB_POOL.wait_closed()
        DB_POOL = None
        print("🛑 MySQL connection pool closed.")

async def get_db():
    """Dependency to get a database connection from the pool"""
    global DB_POOL
    async with DB_POOL.acquire() as conn:
        yield conn

