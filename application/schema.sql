PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    surname TEXT NOT NULL CHECK (length(trim(surname)) > 0),
    name TEXT NOT NULL, patronymic TEXT NOT NULL, address TEXT NOT NULL,
    phone TEXT NOT NULL, login TEXT NOT NULL UNIQUE CHECK (length(trim(login)) > 0),
    password TEXT NOT NULL CHECK (length(password) > 0)
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fio TEXT NOT NULL CHECK (length(trim(fio)) > 0),
    login TEXT NOT NULL UNIQUE CHECK (length(trim(login)) > 0),
    password TEXT NOT NULL CHECK (length(password) > 0),
    role TEXT NOT NULL CHECK (role IN ('admin', 'staff'))
);

CREATE TABLE IF NOT EXISTS countries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0)
);

CREATE TABLE IF NOT EXISTS hotels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    country_id INTEGER NOT NULL REFERENCES countries(id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    address TEXT NOT NULL,
    climate TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tours (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    base_price INTEGER NOT NULL CHECK (base_price > 0)
);

CREATE TABLE IF NOT EXISTS discounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    amount INTEGER NOT NULL CHECK (amount >= 0),
    is_stackable INTEGER NOT NULL CHECK (is_stackable IN (0, 1))
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER NOT NULL REFERENCES clients(id),
    date TEXT NOT NULL,
    dep_date TEXT NOT NULL,
    total INTEGER NOT NULL CHECK (total >= 0),
    discount_total INTEGER NOT NULL CHECK (discount_total >= 0),
    status TEXT NOT NULL CHECK (status IN ('active', 'cancelled')),
    employee_id INTEGER REFERENCES employees(id)
);

CREATE TABLE IF NOT EXISTS sale_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    tour_id INTEGER NOT NULL REFERENCES tours(id),
    weeks INTEGER NOT NULL CHECK (weeks IN (1, 2, 4)),
    price INTEGER NOT NULL CHECK (price > 0)
);

CREATE INDEX IF NOT EXISTS idx_hotels_country ON hotels(country_id);
CREATE INDEX IF NOT EXISTS idx_tours_hotel ON tours(hotel_id);
CREATE INDEX IF NOT EXISTS idx_sales_date ON sales(date);
CREATE INDEX IF NOT EXISTS idx_sales_departure ON sales(dep_date);
CREATE INDEX IF NOT EXISTS idx_sales_client ON sales(client_id);
CREATE INDEX IF NOT EXISTS idx_sales_employee ON sales(employee_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_tour ON sale_items(tour_id);
