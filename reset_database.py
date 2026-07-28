from database import DB_PATH, initialize_database

if __name__ == "__main__":
    initialize_database(DB_PATH, reset=True)
    print(f"Database reset and seeded: {DB_PATH}")
    print("Advisor: advisor@nmu.edu.eg / Advisor@123")
    print("Student: 20260001 / Student@123")
