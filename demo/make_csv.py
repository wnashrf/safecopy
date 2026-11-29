"""Build a fictional clinic dataset for the Anonymiser demo. Run: .venv/Scripts/python -m demo.make_csv

Everything is made up: names are random combinations, MyKad numbers use place-of-birth codes 17-20 (never issued
by JPN), e-mails use .example, phones are random. Towns and postcodes are real places, which is not personal data.
The notes column sometimes mentions a person or phone number, as real free-text fields do.
"""
import csv
import random
from datetime import date

from demo.make_docs import OUT

CSV = OUT / "pesakit_klinik.csv"
TODAY = date(2026, 11, 1)

MALAY_M = "Ahmad Mohd Muhammad Hafiz Faizal Azman Rizal Amirul Haziq Firdaus Syafiq Hakim Zulkifli Kamal Rosli".split()
MALAY_F = "Siti Nur Nurul Aisyah Farah Zaleha Rohani Noraini Syafiqah Hidayah Aminah Zulaikha Atikah Hasnah".split()
MALAY_FATHER = "Rahman Ismail Osman Hamid Zakaria Kamarudin Yusof Ibrahim Hassan Ali Abdullah Salleh Jaafar".split()
CHINESE_SUR = "Tan Lim Lee Wong Ng Chan Ooi Teoh Yap Chong Lau Goh".split()
CHINESE_GIVEN = "Boon Huat Mei Ling Siew Wei Jia Hui Kok Keong Teck Seng Li Ying Chee".split()
INDIAN_GIVEN_M = "Thanabalan Ravi Suresh Ganesh Kumar Arumugam Vijay Prakash".split()
INDIAN_GIVEN_F = "Kavitha Rajeswari Priya Deepa Saraswathy Lakshmi Meena".split()
INDIAN_FATHER = "Krishnan Muniandy Subramaniam Muthusamy Selvarajah Ramasamy Velu".split()

PLACES = [("43000", "Kajang", "Selangor"), ("43300", "Seri Kembangan", "Selangor"), ("40100", "Shah Alam", "Selangor"),
          ("47000", "Sungai Buloh", "Selangor"), ("50450", "Kuala Lumpur", "W.P. Kuala Lumpur"),
          ("56000", "Cheras", "W.P. Kuala Lumpur"), ("81300", "Skudai", "Johor"), ("83000", "Batu Pahat", "Johor"),
          ("30000", "Ipoh", "Perak"), ("10200", "George Town", "Pulau Pinang"), ("25000", "Kuantan", "Pahang"),
          ("88000", "Kota Kinabalu", "Sabah")]
DIAGNOSES = ["Darah tinggi", "Kencing manis jenis 2", "Asma", "Demam denggi", "Gastritis", "Migrain",
             "Selesema", "Sakit belakang", "Ekzema", "Anemia"]
NOTES = ["", "", "", "Tiada", "Alergi penisilin", "Susulan dalam 2 minggu", "Rujuk pakar mata",
         "Pesakit dirujuk oleh Dr. {doctor}", "Waris: {kin}, tel {phone}", "Hubungi semula di {phone}",
         "Temu janji dibuat oleh {kin}"]


def person(rng):
    male = rng.random() < 0.5
    kind = rng.choices(["malay", "chinese", "indian"], [0.6, 0.25, 0.15])[0]
    if kind == "malay":
        name = f"{rng.choice(MALAY_M if male else MALAY_F)} {'bin' if male else 'binti'} {rng.choice(MALAY_FATHER)}"
    elif kind == "chinese":
        name = f"{rng.choice(CHINESE_SUR)} {rng.choice(CHINESE_GIVEN)} {rng.choice(CHINESE_GIVEN)}"
    else:
        name = (f"{rng.choice(INDIAN_GIVEN_M if male else INDIAN_GIVEN_F)} {'a/l' if male else 'a/p'} "
                f"{rng.choice(INDIAN_FATHER)}")
    return name, male


def phone(rng):
    return f"01{rng.choice('2346789')}-{rng.randint(100, 999)} {rng.randint(1000, 9999)}"


def row(rng, i):
    name, male = person(rng)
    dob = date(rng.randint(1940, 2008), rng.randint(1, 12), rng.randint(1, 28))
    age = TODAY.year - dob.year - ((TODAY.month, TODAY.day) < (dob.month, dob.day))
    last = rng.choice("13579" if male else "02468")  # MyKad: last digit odd for men, even for women
    mykad = f"{dob:%y%m%d}-{rng.randint(17, 20)}-{rng.randint(100, 999)}{last}"
    postcode, town, state = rng.choice(PLACES)
    note = rng.choice(NOTES).format(doctor=person(rng)[0], kin=person(rng)[0], phone=phone(rng))
    email = f"{name.split()[0].lower()}{rng.randint(1, 99)}@mel.example"
    return {"id_rekod": f"R{i:04d}", "nama": name, "no_kp": mykad, "telefon": phone(rng), "emel": email,
            "tarikh_lahir": f"{dob:%d/%m/%Y}", "umur": age, "jantina": "Lelaki" if male else "Perempuan",
            "poskod": postcode, "bandar": town, "negeri": state, "diagnosis": rng.choice(DIAGNOSES),
            "kos_rawatan_rm": round(rng.uniform(30, 900), 2), "catatan": note}


def main(n=2000, seed=8):
    rng = random.Random(seed)
    rows = [row(rng, i + 1) for i in range(n)]
    OUT.mkdir(exist_ok=True)
    with CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return CSV


if __name__ == "__main__":
    print(main())
