"""Deterministic two-account data for report authorization and query tests."""
import sqlite3

from models.schema import SCHEMA_SQL


def populate(db):
    db.executescript(SCHEMA_SQL)
    for uid, role in enumerate(
        ("admin", "consumer", "consumer", "billing_officer", "billing_officer", "technician", "technician"),
        1,
    ):
        db.execute(
            "INSERT INTO users(id,username,email,password_hash,full_name,role) VALUES(?,?,?,?,?,?)",
            (uid, f"user{uid}", f"user{uid}@example.test", "unused", f"User {uid}", role),
        )
    db.execute("INSERT INTO tariffs(id,name,connection_type,slabs_json) VALUES(1,'Standard','residential','[]')")
    for i, suffix, area, period, extra in [(1,"A","North","2025-01","2025-03"),(2,"B","South","2025-02","2025-04")]:
        db.execute(
            "INSERT INTO consumers(id,user_id,consumer_code,address,service_area,assigned_billing_officer_id) VALUES(?,?,?,?,?,?)",
            (i,i+1,f"C-{suffix}","Test address",area,i+3),
        )
        db.execute(
            "INSERT INTO technicians(id,user_id,employee_code,service_area) VALUES(?,?,?,?)",
            (i,i+5,f"T-{suffix}",area),
        )
        db.execute(
            "INSERT INTO connections(id,connection_number,consumer_id,tariff_id,connection_type,service_address,service_area) VALUES(?,?,?,1,'residential','Test',?)",
            (i,f"CON-{suffix}",i,area),
        )
        db.execute(
            "INSERT INTO meters(id,meter_number,connection_id,current_reading) VALUES(?,?,?,100)",
            (i,f"M-{suffix}",i),
        )
        for j, month, status, units, faulty in [(0,period,"verified",10,0),(1,extra,"verified",20,0),(2,extra,"pending",5,1)]:
            rid=i*10+j
            db.execute(
                "INSERT INTO meter_readings(id,meter_id,connection_id,billing_period,reading_date,previous_reading,current_reading,consumption_units,recorded_by,status,is_faulty) VALUES(?,?,?,?,?,0,10,?,?,?,?)",
                (rid,i,i,month,month+"-15",units,i+5,status,faulty),
            )
        db.execute(
            """INSERT INTO bills(id,bill_number,connection_id,consumer_id,meter_reading_id,tariff_id,billing_period,issue_date,due_date,previous_reading,current_reading,units_consumed,energy_charge,total_amount,breakdown_json)
             VALUES(?,?,?,?,?,1,?,'2025-01-15','2025-02-15',0,10,10,100,100,'{}')""",
            (i,f"B-{suffix}",i,i,i*10,period),
        )
        db.execute(
            "INSERT INTO payments(receipt_number,bill_id,consumer_id,amount,payment_method,transaction_ref) VALUES(?,?,?,10,'cash',?)",
            (f"P-{suffix}",i,i,f"TX-{suffix}"),
        )
        for prefix,status,resolved in [("Q","Pending",None),("QR","Resolved","2025-01-02 00:00:00")]:
            db.execute(
                "INSERT INTO complaints(complaint_code,consumer_id,subject,description,status,created_at,resolved_at) VALUES(?,?,'Test','Test',?,'2025-01-01 00:00:00',?)",
                (f"{prefix}-{suffix}",i,status,resolved),
            )
        db.execute(
            "INSERT INTO service_assignments(technician_id,service_area,consumer_id,connection_id) VALUES(?,?,?,?)",
            (i,area,i,i),
        )
        for prefix,status,condition in [("R","Assigned","faulty"),("RC","Completed","good")]:
            db.execute(
                """INSERT INTO maintenance_records(request_code,technician_id,title,priority,status,scheduled_date,completed_date,meter_condition)
                VALUES(?,?,'Visit','high',?,'2025-01-03',?,?)""",
                (f"{prefix}-{suffix}",i,status,"2025-01-04" if status=="Completed" else None,condition),
            )
    db.execute("INSERT INTO connections(connection_number,consumer_id,tariff_id,connection_type,service_address) VALUES('CON-C',1,1,'residential','Test')")
    db.commit()


def sample_db():
    db = sqlite3.connect(":memory:")
    populate(db)
    return db
