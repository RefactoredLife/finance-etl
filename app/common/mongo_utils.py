import hashlib
from pymongo.errors import BulkWriteError
import logging
from datetime import datetime

def make_dedup_key(record):
    # Convert date to UTC because mongodb stores it as UTC. Whoever reads it from mongodb will get the UTC date
    record['Date'] = record['Date'].tz_convert('UTC')

    # Convert Date to YYYY-MM-DD string for consistency
    if isinstance(record['Date'], str):
        date_str = record['Date']
    elif hasattr(record['Date'], 'strftime'):
        date_str = record['Date'].strftime('%Y-%m-%d')
    else:
        date_str = str(record['Date'])  # fallback

    # Normalize description
    description = record.get('Description', '').strip().lower()

    # Format amount consistently
    amount = float(record.get('Amount', 0.0))

    key_str = f"{date_str}_{description}_{amount:.2f}"
    return hashlib.sha256(key_str.encode('utf-8')).hexdigest()

def backfil_dedup_key(collection):
    batch_size = 500
    cursor = collection.find({"dedup_key": {"$exists": False}})

    count = 0
    for doc in cursor:
        try:
            dedup_key = make_dedup_key(doc)
            collection.update_one(
                {"_id": doc["_id"]},
                {"$set": {"dedup_key": dedup_key}}
            )
            count += 1
            if count % batch_size == 0:
                print(f"Updated {count} documents...")
        except Exception as e:
            print(f"Error updating _id={doc['_id']}: {e}")

    print(f"✅ Finished updating {count} documents.")

def create_index(collection):
    collection.create_index("dedup_key", unique=True)

def save_to_mongo(df, collection):
    df = df.fillna("")

    # Convert DataFrame to list of dicts
    data = df.to_dict(orient='records')

    # Add dedup_key to each record
    df['Amount'] = -df['Amount']
    for record in data:
        record['dedup_key'] = make_dedup_key(record)
    df['Amount'] = -df['Amount']

    # Insert all records
    try:
        collection.insert_many(data, ordered=False)
    except BulkWriteError as bwe:
        for error in bwe.details['writeErrors']:
            logging.debug(f"Skipped duplicate: {error['keyValue']}")
        logging.info(f"Inserted {bwe.details['nInserted']} documents. Skipped {len(bwe.details['writeErrors'])} duplicates.")
    except Exception as e:
        print(f"Insert error (likely due to duplicates): {e}")
                
def deduplicate(collection):
    # Step 1: Group by fields to find duplicates
    pipeline = [
        {
            "$addFields": {
                "_normalizedDate": {
                    "$cond": [
                        { "$eq": [{ "$type": "$Date" }, "date"] },
                        { "$dateToString": { "format": "%Y-%m-%d", "date": "$Date" } },
                        "$Date"  # leave as-is if already a string
                    ]
                }
            }
        },
        {
            "$group": {
                "_id": {
                    "Date": "$_normalizedDate",
                    "Description": "$Description",
                    "Amount": "$Amount"
                },
                "ids": {"$addToSet": "$_id"},
                "count": {"$sum": 1}
            }
        },
        {
            "$match": {
                "count": {"$gt": 1}
            }
        }
    ]

    duplicates = list(collection.aggregate(pipeline))

    # Step 2: Remove all but one document from each group
    to_delete = []

    for group in duplicates:
        ids = group['ids']
        ids_to_remove = ids[1:]  # Keep the first, remove the rest
        to_delete.extend(ids_to_remove)

    if to_delete:
        result = collection.delete_many({"_id": {"$in": to_delete}})
        print(f"Deleted {result.deleted_count} duplicate documents.")
    else:
        print("No duplicates found.")

def normalize_date(collection):
    cursor = collection.find({"Date": {"$type": "string"}})

    updated_count = 0

    for doc in cursor:
        date_str = doc['Date']
        try:
            # Convert string to datetime object
            date_obj = datetime.strptime(date_str, "%Y-%m-%d")
            
            # Update the document with the normalized date
            collection.update_one(
                {"_id": doc["_id"]},
                {"$set": {"Date": date_obj}}
            )
            updated_count += 1
        except ValueError:
            print(f"Skipping invalid date string: {date_str}")

    print(f"Normalized {updated_count} Date fields to ISODate format.")
           