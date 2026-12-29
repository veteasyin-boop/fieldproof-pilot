import os

from apps.api.main import (
    DEFAULT,
    IST,
    analyze,
    db,
    dt,
    flag,
    phone,
    random,
    seed_users,
    uid,
)


def seed() -> None:
    if os.getenv("DEMO") != "1":
        raise RuntimeError("Cannot seed production")
    with db(uid("tenant:" + os.getenv("DEMO_SLUG", "greenfield"))) as s:
        if s.rows("seed"):
            return
        if not s.rows("tenant"):
            seed_users(s, "Greenfield Agri")
        s.save("seed", {})
        s.save("campaigns", DEFAULT.copy())
        rng = random.Random(19)
        staff = [s.get("users", uid("field"))] + [
            s.save(
                "users",
                dict(
                    name=name,
                    role="field",
                    manager=uid("manager"),
                    active=True,
                    **phone(str(6100000000 + i)),
                ),
            )
            for i, name in enumerate(
                ["Priya Sharma", "Rahul Verma", "Sneha Patil", "Amit Kumar"]
            )
        ]
        products = [
            s.save(
                "products",
                {
                    "name": n,
                    "messages": ["फसल की सुरक्षा", "बेहतर पैदावार", "कीट नियंत्रण"],
                    "version": 1,
                },
            )
            for n in [
                "Bayer Nativo",
                "Pioneer 3396",
                "Kavach Gold",
                "Urea Plus",
                "Coragen",
            ]
        ]
        n = 0
        for day in range(30):
            for j in range(2 + rng.randrange(5)):
                when = dt.datetime.now(IST).replace(
                    hour=15 - j, minute=30, second=0
                ) - dt.timedelta(days=day)
                village, district, state = rng.choice(
                    [
                        ("Rampur", "Meerut", "Uttar Pradesh"),
                        ("Baramati", "Pune", "Maharashtra"),
                        ("Kheda", "Anand", "Gujarat"),
                        ("Sanganer", "Jaipur", "Rajasthan"),
                        ("Niphad", "Nashik", "Maharashtra"),
                        ("Khanna", "Ludhiana", "Punjab"),
                        ("Sehore", "Bhopal", "Madhya Pradesh"),
                        ("Chakan", "Pune", "Maharashtra"),
                    ]
                )
                p = rng.choice(products)
                u = rng.choice(staff)
                m = s.save(
                    "meetings",
                    {
                        "date": when.isoformat()[:16],
                        "village": village,
                        "district": district,
                        "state": state,
                        "owner": u["id"],
                        "executive": u["name"],
                        "product": p["name"],
                        "product_id": p["id"],
                        "status": "Closed" if day or j > 1 else "In progress",
                    },
                )
                for k in range(rng.randrange(16, 40)):
                    n += 1
                    f = s.save(
                        "farmers",
                        dict(
                            name="Farmer " + str(n),
                            language="Hindi",
                            blocked=False,
                            **phone(str(8000000000 + n)),
                        ),
                    )
                    v = s.save(
                        "attendees",
                        {
                            "meeting": m["id"],
                            "name": f["name"],
                            "farmer": f["id"],
                            "mobile": f["mobile"],
                            "consent": "verified",
                            "added": when.timestamp(),
                        },
                    )
                    if k >= 10:
                        continue
                    outcome = rng.choices(
                        ["completed", "no_answer", "partial", "busy", "failed"],
                        [70, 13, 9, 5, 3],
                    )[0]
                    x = s.save(
                        "calls",
                        {
                            "meeting": m["id"],
                            "provider_id": uid(),
                            "at": when.timestamp(),
                            "farmer": f["id"],
                            "attendee": v["id"],
                            "outcome": outcome,
                            "duration": 73
                            if outcome == "completed"
                            else 24
                            if outcome == "partial"
                            else 0,
                            "cost": 4
                            if outcome == "completed"
                            else 2
                            if outcome == "partial"
                            else 0,
                            "opening": "नमस्ते, मैं Greenfield Agri की AI सहायक हूँ। कॉल रिकॉर्ड हो रही है। क्या हम बात कर सकते हैं?",
                        },
                    )
                    analyze(s, m, x)
                if j == 0 and day % 3 == 0:
                    flag(s, m, "Location mismatch", "GPS is 12 km from village centre")


if __name__ == "__main__":
    seed()
