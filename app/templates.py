"""Database templates: schema + generated demo rows (~20+ per table).

Seeds are built programmatically for variety: repeated values (companies,
cities, categories, grades, genres) so GROUP BY / filtering makes sense, plus
NULLs and near-duplicate values for realistic query exercises. Everything is
deterministic, so "Regenerate" always restores exactly the same data.
"""


# ── SQL literal helpers ───────────────────────────────────

def _lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _insert(table: str, cols: list[str], rows: list) -> str:
    if not rows:
        return ""
    body = ",\n ".join("(" + ", ".join(_lit(c) for c in r) + ")" for r in rows)
    return f"INSERT INTO {table} ({', '.join(cols)}) VALUES\n {body};\n"


_FIRST = ["Ana", "Carlos", "Maria", "Pedro", "Laura", "Javier", "Sofia", "Miguel",
          "Elena", "Roberto", "Lucia", "David", "Marta", "Sergio", "Cristina", "Pablo",
          "Nuria", "Alberto", "Raquel", "Diego", "Sara", "Ivan", "Beatriz", "Hugo"]
_LAST = ["Garcia", "Lopez", "Fernandez", "Martinez", "Sanchez", "Romero", "Blanco", "Torres",
         "Morales", "Jimenez", "Ruiz", "Diaz", "Alvarez", "Moreno", "Munoz", "Gil",
         "Serrano", "Castro", "Ortega", "Rubio", "Vega", "Cano", "Prieto", "Ramos"]


def _name(i: int) -> str:
    return f"{_FIRST[i % len(_FIRST)]} {_LAST[i % len(_LAST)]}"


# ── contacts (address book) ───────────────────────────────

CONTACTS_SCHEMA = """
CREATE TABLE contacts (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    email   TEXT,
    phone   TEXT,
    company TEXT,
    city    TEXT,
    notes   TEXT
);
CREATE TABLE groups (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT
);
CREATE TABLE contact_groups (
    id         INTEGER PRIMARY KEY,
    contact_id INTEGER REFERENCES contacts(id),
    group_id   INTEGER REFERENCES groups(id)
);
"""


def _contacts_seed() -> str:
    companies = ["Tech Solutions SL", "Innovatech SA", "DataSoft SL", "Global Trade SL",
                 "CUNEF", None, "Freelance", "Tech Solutions SL", "Innovatech SA", "Partner SL"]
    cities = ["Madrid", "Barcelona", "Seville", "Valencia", "Bilbao", "Madrid", "Barcelona", "Malaga"]
    notes = ["Key account", "University friend", "Head of purchasing", None, "IT manager",
             "Cousin", None, "Web designer", "Guest lecturer", "Business partner"]
    contacts = []
    for i in range(24):
        first, last = _FIRST[i], _LAST[i]
        contacts.append((
            i + 1, f"{first} {last}",
            f"{first.lower()}.{last.lower()}@example.com",
            f"+34 6{i%9}{i%10} {100+i} {200+i:03d}",
            companies[i % len(companies)],
            cities[i % len(cities)],
            notes[i % len(notes)],
        ))
    groups = [
        (1, "Work", "Professional colleagues"),
        (2, "Clients", "Current or potential clients"),
        (3, "Friends", "Personal contacts"),
        (4, "Family", "Family members"),
        (5, "VIP", "Priority contacts"),
    ]
    memberships = []
    mid = 1
    for c in range(1, 25):
        memberships.append((mid, c, (c % 5) + 1)); mid += 1
        if c % 3 == 0:  # some contacts belong to a second group
            memberships.append((mid, c, ((c + 2) % 5) + 1)); mid += 1
    return (
        _insert("contacts", ["id", "name", "email", "phone", "company", "city", "notes"], contacts)
        + _insert("groups", ["id", "name", "description"], groups)
        + _insert("contact_groups", ["id", "contact_id", "group_id"], memberships)
    )


# ── store (small shop) ────────────────────────────────────

STORE_SCHEMA = """
CREATE TABLE customers (
    id      INTEGER PRIMARY KEY,
    name    TEXT,
    city    TEXT,
    segment TEXT
);
CREATE TABLE products (
    id       INTEGER PRIMARY KEY,
    name     TEXT,
    category TEXT,
    price    REAL,
    stock    INTEGER
);
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    date        TEXT,
    status      TEXT
);
CREATE TABLE order_lines (
    id         INTEGER PRIMARY KEY,
    order_id   INTEGER REFERENCES orders(id),
    product_id INTEGER REFERENCES products(id),
    quantity   INTEGER,
    unit_price REAL
);
"""


def _store_seed() -> str:
    cities = ["Madrid", "Barcelona", "Seville", "Valencia", "Bilbao", "Malaga"]
    customers = [
        (i + 1, _name(i), cities[i % len(cities)], "Business" if i % 3 == 0 else "Individual")
        for i in range(24)
    ]
    pnames = ["Laptop Pro 15", "Laptop Air 13", "27\" Monitor", "24\" Monitor", "Mechanical Keyboard",
              "Wireless Keyboard", "Wireless Mouse", "Gaming Mouse", "BT Headphones", "USB Headset",
              "HD Webcam", "4K Webcam", "1TB SSD", "2TB SSD", "USB-C Hub", "Docking Station",
              "Ergonomic Chair", "Office Chair", "Height-Adj Desk", "Standing Desk", "Desk Lamp",
              "Laptop Stand", "Cable Kit", "Router AX"]
    cats = ["Computing", "Computing", "Computing", "Computing", "Peripherals", "Peripherals",
            "Peripherals", "Peripherals", "Audio", "Audio", "Peripherals", "Peripherals",
            "Storage", "Storage", "Peripherals", "Peripherals", "Furniture", "Furniture",
            "Furniture", "Furniture", "Accessories", "Accessories", "Accessories", "Networking"]
    prices = [1299.99, 999.99, 349.99, 199.99, 89.99, 49.99, 45.99, 59.99, 129.99, 49.99,
              79.99, 149.99, 119.99, 199.99, 39.99, 189.99, 449.99, 199.99, 699.99, 549.99,
              29.99, 39.99, 19.99, 129.99]
    products = [(i + 1, pnames[i], cats[i], prices[i], (i * 7 % 40) + 5) for i in range(24)]
    statuses = ["Delivered", "Delivered", "Pending", "Shipped", "Cancelled"]
    orders = [(i + 1, (i % 24) + 1, f"2025-{(i % 12) + 1:02d}-{(i % 27) + 1:02d}",
               statuses[i % len(statuses)]) for i in range(24)]
    lines = []
    lid = 1
    for o in range(1, 25):
        for k in range((o % 3) + 1):
            pid = ((o + k * 5) % 24) + 1
            lines.append((lid, o, pid, (k % 3) + 1, prices[pid - 1])); lid += 1
    return (
        _insert("customers", ["id", "name", "city", "segment"], customers)
        + _insert("products", ["id", "name", "category", "price", "stock"], products)
        + _insert("orders", ["id", "customer_id", "date", "status"], orders)
        + _insert("order_lines", ["id", "order_id", "product_id", "quantity", "unit_price"], lines)
    )


# ── 1. tasks (single table) ───────────────────────────────

TASKS_SCHEMA = """
CREATE TABLE tasks (
    id       INTEGER PRIMARY KEY,
    title    TEXT NOT NULL,
    category TEXT,              -- 'Work' | 'Study' | 'Home' | 'Personal'
    priority TEXT,              -- 'low' | 'medium' | 'high'
    done     INTEGER DEFAULT 0, -- 0 = pending, 1 = completed
    due_date TEXT
);
"""


def _tasks_seed() -> str:
    titles = ["Prepare MCP demo", "Review exercises", "Reset the server", "Write SQL worksheet",
              "Back up grades", "Order lab coffee", "Publish slides", "Fix broken example",
              "Grade assignments", "Update syllabus", "Email students", "Book the classroom",
              "Test the tunnel", "Draft exam", "Record lecture", "Clean dataset",
              "Plan next session", "Answer forum", "Print handouts", "Rehearse talk",
              "Tag recordings", "Archive last term", "Renew licenses", "Sync calendar"]
    cats = ["Work", "Study", "Home", "Personal"]
    prios = ["low", "medium", "high"]
    rows = []
    for i in range(24):
        due = None if i % 5 == 0 else f"2026-07-{(i % 27) + 1:02d}"
        rows.append((i + 1, titles[i], cats[i % 4], prios[i % 3], i % 2, due))
    return _insert("tasks", ["id", "title", "category", "priority", "done", "due_date"], rows)


# ── 2. library (two tables + FK) ──────────────────────────

LIBRARY_SCHEMA = """
CREATE TABLE authors (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    country    TEXT,
    birth_year INTEGER
);
CREATE TABLE books (
    id        INTEGER PRIMARY KEY,
    title     TEXT NOT NULL,
    author_id INTEGER REFERENCES authors(id),
    genre     TEXT,
    year      INTEGER,
    copies    INTEGER DEFAULT 1
);
"""


def _library_seed() -> str:
    countries = ["Colombia", "United Kingdom", "Japan", "Chile", "United States", "France",
                 "Spain", "United Kingdom", "United States", "Japan", "Spain", "France"]
    authors = [(i + 1, _name(i), countries[i % len(countries)], 1900 + (i * 7 % 80)) for i in range(20)]
    genres = ["Magical realism", "Romance", "Fiction", "Dystopia", "Satire", "Sci-Fi",
              "Mystery", "Poetry", "Fiction", "Romance", "Sci-Fi", "Mystery"]
    titles = ["The Silent River", "Autumn Letters", "Northbound", "Glass Cities", "The Quiet War",
              "Orbit Zero", "The Locked Room", "Verses at Dawn", "Paper Moons", "Summer Vows",
              "Signal Lost", "The Missing Hour", "Deep Field", "Winter Harvest", "Echoes",
              "The Cartographer", "Red Meridian", "Small Gods of Madrid", "The Ninth Gate",
              "Blue Interval", "The Last Archive", "Held Breath", "Fault Lines", "The Long Noon"]
    books = [(i + 1, titles[i], (i % 20) + 1, genres[i % len(genres)],
              1950 + (i * 3 % 70), (i % 6) + 1) for i in range(24)]
    return (
        _insert("authors", ["id", "name", "country", "birth_year"], authors)
        + _insert("books", ["id", "title", "author_id", "genre", "year", "copies"], books)
    )


# ── 3. school (junction with grades) ──────────────────────

SCHOOL_SCHEMA = """
CREATE TABLE students (
    id     INTEGER PRIMARY KEY,
    name   TEXT NOT NULL,
    email  TEXT,
    year   INTEGER
);
CREATE TABLE courses (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    credits INTEGER,
    teacher TEXT
);
CREATE TABLE enrollments (
    id         INTEGER PRIMARY KEY,
    student_id INTEGER REFERENCES students(id),
    course_id  INTEGER REFERENCES courses(id),
    grade      REAL
);
"""


def _school_seed() -> str:
    students = [(i + 1, _name(i), f"{_FIRST[i].lower()}{i}@uni.edu", (i % 4) + 1) for i in range(24)]
    cnames = ["Intro to AI", "Databases", "Statistics", "Machine Learning",
              "Web Development", "Algorithms", "Ethics in AI", "Data Visualization"]
    teachers = ["Dr. Alvarez", "Dr. Ruiz", "Dr. Nunez", "Dr. Alvarez",
                "Dr. Costa", "Dr. Ruiz", "Dr. Nunez", "Dr. Costa"]
    credits = [6, 6, 4, 6, 4, 6, 3, 4]
    courses = [(i + 1, cnames[i], credits[i], teachers[i]) for i in range(8)]
    grades = [8.5, 7.0, 6.5, None, 9.0, 8.0, 5.5, 7.5, 9.5, 8.8, 7.0, 6.0, None, 8.5, 9.0, 7.5]
    enr = []
    eid = 1
    for s in range(1, 25):
        for k in range(2 + (s % 2)):  # 2-3 courses each
            course = ((s + k * 3) % 8) + 1
            enr.append((eid, s, course, grades[(s + k) % len(grades)])); eid += 1
    return (
        _insert("students", ["id", "name", "email", "year"], students)
        + _insert("courses", ["id", "name", "credits", "teacher"], courses)
        + _insert("enrollments", ["id", "student_id", "course_id", "grade"], enr)
    )


# ── 4. blog (five tables, many-to-many) ───────────────────

BLOG_SCHEMA = """
CREATE TABLE users (
    id       INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    email    TEXT,
    joined   TEXT
);
CREATE TABLE posts (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER REFERENCES users(id),
    title      TEXT NOT NULL,
    body       TEXT,
    published  INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE comments (
    id         INTEGER PRIMARY KEY,
    post_id    INTEGER REFERENCES posts(id),
    user_id    INTEGER REFERENCES users(id),
    body       TEXT,
    created_at TEXT
);
CREATE TABLE tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE post_tags (
    id      INTEGER PRIMARY KEY,
    post_id INTEGER REFERENCES posts(id),
    tag_id  INTEGER REFERENCES tags(id)
);
"""


def _blog_seed() -> str:
    users = [(i + 1, _FIRST[i].lower() + str(i), f"{_FIRST[i].lower()}@blog.com",
              f"2025-{(i % 12) + 1:02d}-{(i % 27) + 1:02d}") for i in range(20)]
    ptitles = ["Getting started with MCP", "SQLite is underrated", "Agents in production",
               "Teaching databases", "Why JOINs matter", "The GROUP BY trap", "Indexes 101",
               "Prompt design notes", "From notebook to app", "Data cleaning tips",
               "Vector search basics", "Evaluating agents", "The reset button pattern",
               "Offline-first tools", "Reading query plans", "Small data, big lessons",
               "Foreign keys explained", "Seeding demo data", "A tour of PRAGMA",
               "Building an admin panel", "Diagrams from schemas", "Import & export SQL",
               "Naming things well", "Tabs vs spaces (again)"]
    posts = [(i + 1, (i % 20) + 1, ptitles[i], "Body text for " + ptitles[i] + ".",
              i % 4 != 0, f"2025-{(i % 12) + 1:02d}-{(i % 27) + 1:02d}") for i in range(24)]
    bodies = ["Great intro, thanks!", "Clear and useful.", "Totally agree.", "Nice approach.",
              "Could you expand on this?", "Bookmarked.", "This helped a lot.", "Not sure I agree.",
              "Works for me.", "Any code sample?"]
    comments = []
    cid = 1
    for p in range(1, 25):
        for k in range((p % 3)):  # 0-2 comments per post
            comments.append((cid, p, ((p + k) % 20) + 1, bodies[(p + k) % len(bodies)],
                             f"2025-{(p % 12) + 1:02d}-{(k + 10):02d}")); cid += 1
    tags = [(i + 1, t) for i, t in enumerate(
        ["mcp", "sqlite", "ai", "teaching", "python", "sql", "agents", "data", "web", "tips"])]
    pt = []
    ptid = 1
    for p in range(1, 25):
        for k in range((p % 2) + 1):  # 1-2 tags per post
            pt.append((ptid, p, ((p + k * 3) % 10) + 1)); ptid += 1
    return (
        _insert("users", ["id", "username", "email", "joined"], users)
        + _insert("posts", ["id", "user_id", "title", "body", "published", "created_at"], posts)
        + _insert("comments", ["id", "post_id", "user_id", "body", "created_at"], comments)
        + _insert("tags", ["id", "name"], tags)
        + _insert("post_tags", ["id", "post_id", "tag_id"], pt)
    )


# ── 5. movies (multiple relationships) ────────────────────

MOVIES_SCHEMA = """
CREATE TABLE people (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    birth_year INTEGER,
    country    TEXT
);
CREATE TABLE studios (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    founded INTEGER
);
CREATE TABLE movies (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    year        INTEGER,
    genre       TEXT,
    director_id INTEGER REFERENCES people(id),
    studio_id   INTEGER REFERENCES studios(id),
    rating      REAL
);
CREATE TABLE cast_members (
    id        INTEGER PRIMARY KEY,
    movie_id  INTEGER REFERENCES movies(id),
    person_id INTEGER REFERENCES people(id),
    role      TEXT
);
"""


def _movies_seed() -> str:
    countries = ["United States", "United Kingdom", "South Korea", "France", "Spain",
                 "Australia", "Ireland", "Japan"]
    people = [(i + 1, _name(i + 5), 1950 + (i * 3 % 45), countries[i % len(countries)]) for i in range(24)]
    studios = [(i + 1, n, 1910 + i * 15) for i, n in enumerate(
        ["Warner Bros.", "Universal", "CJ Entertainment", "Paramount", "A24", "StudioCanal"])]
    genres = ["Sci-Fi", "Drama", "Comedy", "Thriller", "Sci-Fi", "Drama", "Thriller", "Comedy"]
    titles = ["Inception", "Oppenheimer", "Barbie", "Parasite", "Interstellar", "The Prestige",
              "Her", "Whiplash", "Dune", "Arrival", "Tenet", "La La Land", "Ex Machina",
              "Nightcrawler", "Sicario", "The Martian", "Gravity", "Moonlight", "Drive",
              "Prisoners", "Blade Runner 2049", "Everything Everywhere", "Past Lives", "Aftersun"]
    ratings = [8.8, 8.4, 7.0, 8.5, 8.7, 8.5, 8.0, 8.5, 8.0, 7.9, 7.4, 8.0, 7.7, 7.8, 7.6,
               8.0, 7.7, 7.4, 7.8, 8.1, 8.0, 7.8, 7.9, 7.8]
    movies = [(i + 1, titles[i], 2005 + (i % 19), genres[i % len(genres)],
               (i % 24) + 1, (i % 6) + 1, ratings[i]) for i in range(24)]
    roles = ["Lead", "Supporting", "Cameo", "Lead", "Supporting"]
    cast = []
    ccid = 1
    for m in range(1, 25):
        for k in range(2):  # two cast entries per film
            cast.append((ccid, m, ((m + k * 7) % 24) + 1, roles[(m + k) % len(roles)])); ccid += 1
    return (
        _insert("people", ["id", "name", "birth_year", "country"], people)
        + _insert("studios", ["id", "name", "founded"], studios)
        + _insert("movies", ["id", "title", "year", "genre", "director_id", "studio_id", "rating"], movies)
        + _insert("cast_members", ["id", "movie_id", "person_id", "role"], cast)
    )


# name -> {description, schema, seed}
TEMPLATES = {
    "blank": {
        "description": "Empty database, no tables. Build your own schema.",
        "schema": "",
        "seed": "",
    },
    "contacts": {
        "description": "Address book: contacts, groups and memberships.",
        "schema": CONTACTS_SCHEMA,
        "seed": _contacts_seed(),
    },
    "store": {
        "description": "Small shop: customers, products, orders and order lines.",
        "schema": STORE_SCHEMA,
        "seed": _store_seed(),
    },
    "tasks": {
        "description": "Level 1 · one table. A to-do list to practice basic SELECT/INSERT/UPDATE.",
        "schema": TASKS_SCHEMA,
        "seed": _tasks_seed(),
    },
    "library": {
        "description": "Level 2 · two tables + a foreign key. Books and their authors — practice JOINs.",
        "schema": LIBRARY_SCHEMA,
        "seed": _library_seed(),
    },
    "school": {
        "description": "Level 3 · a junction table with data. Students, courses and grades — GROUP BY & averages.",
        "schema": SCHOOL_SCHEMA,
        "seed": _school_seed(),
    },
    "blog": {
        "description": "Level 4 · five tables, many-to-many. Users, posts, comments and tags.",
        "schema": BLOG_SCHEMA,
        "seed": _blog_seed(),
    },
    "movies": {
        "description": "Level 5 · multiple relationships. Films, people, studios and cast — the toughest joins.",
        "schema": MOVIES_SCHEMA,
        "seed": _movies_seed(),
    },
}

DEFAULT_TEMPLATE = "contacts"


def template_names() -> list[str]:
    return list(TEMPLATES.keys())


def get_template(name: str) -> dict:
    if name not in TEMPLATES:
        raise KeyError(f"unknown template '{name}'")
    return TEMPLATES[name]
