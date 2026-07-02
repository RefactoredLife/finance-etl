from pymongo import MongoClient
import keyring

def get_mongo_client():
    mongo_url = keyring.get_password("mongodb","MONGO_DB_URL")
    if not mongo_url:
        raise RuntimeError("MongoDB configuration is incomplete: missing /mongodb/MONGO_DB_URL")
    return MongoClient(mongo_url)


def get_email_collection():
    client = get_mongo_client()
    db = client["email_db"]
    return db["emails"]
