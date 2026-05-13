from MARIADB_CREDS import DB_CONFIG
from mariadb import connect
from models.RentalHistory import RentalHistory
from models.Waitlist import Waitlist
from models.Item import Item
from models.Rental import Rental
from models.Customer import Customer
from datetime import date, timedelta


conn = connect(user=DB_CONFIG["username"], password=DB_CONFIG["password"], host=DB_CONFIG["host"],
               database=DB_CONFIG["database"], port=DB_CONFIG["port"])


cur = conn.cursor()


# Query builder helper for filter functions, used to conditionally join queries based on if val is None or not
def build_query(conditions, command="WHERE", sep="AND"):
    active = [(sql, val) for sql, val in conditions if val is not None]

    if not active:
        return ["", []]

    clauses = f" {sep} ".join(sql for sql, _ in active)
    values = [val for _, val in active]

    return f"{command}{' ' if command else ''}{clauses}", values


# Helper to parse address for queries, mainly used to unpack variables to None if parameter is None
def parse_address(address=None):
    if address is None or address == '': return None, None, None, None, None
    add, city, state_zipcode = address.split(", ")
    street_number, street_name = add.split(" ", 1)
    state, zipcode = state_zipcode.split(" ")
    return street_number, street_name, city, state, zipcode


# Helper to parse name for queries, mainly used to unpack variables to None if parameter is None
def parse_name(full_name=None):
    if full_name is None or full_name == '': return None, None
    return full_name.split(" ", 1)


def add_item(new_item: Item = None):
    """
    new_item - An Item object containing a new item to be inserted into the DB in the item table.
        new_item and its attributes will never be None.
    """
    cur.execute("INSERT INTO item "
                "(i_item_sk, i_item_id, i_rec_start_date, i_product_name, i_brand, i_category, i_manufact, i_current_price, i_num_owned)"
                "VALUES ((SELECT MAX(i_item_sk) FROM item) + 1, ?, CONCAT(?, '-01-01'), ?, ?, ?, ?, ?, ?)",
                (new_item.item_id,
                 new_item.start_year,
                 new_item.product_name,
                 new_item.brand,
                 new_item.category,
                 new_item.manufact,
                 new_item.current_price,
                 new_item.num_owned))


def add_customer(new_customer: Customer = None):
    """
    new_customer - A Customer object containing a new customer to be inserted into the DB in the customer table.
        new_customer and its attributes will never be None.
        address ex. 123 Main St, Springfield, IL 62701
    """
    street_number, street_name, city, state, zipcode = parse_address(new_customer.address)
    first_name, last_name = parse_name(new_customer.name)

    cur.execute("INSERT INTO customer_address (ca_address_sk, ca_street_number, ca_street_name, ca_city, ca_state, ca_zip)  "
                "VALUES ((SELECT MAX(ca_address_sk) FROM customer_address) + 1, ?, ?, ?, ?, ?)",
                (street_number, street_name, city, state, zipcode))

    cur.execute("INSERT INTO customer (c_customer_sk, c_customer_id, c_first_name, c_last_name, c_email_address, c_current_addr_sk)"
                "VALUES ((SELECT MAX(c_customer_sk) FROM customer) + 1, ?, ?, ?, ?, (SELECT MAX(ca_address_sk) FROM customer_address))",
                (new_customer.customer_id,
                 first_name,
                 last_name,
                 new_customer.email))


def edit_customer(original_customer_id: str = None, new_customer: Customer = None):
    """
    original_customer_id - A string containing the customer id for the customer to be edited.
    new_customer - A Customer object containing attributes to update. If an attribute is None, it should not be altered.
    """
    first_name, last_name = parse_name(new_customer.name)

    query, values = build_query([
        ("c_customer_id = ?", new_customer.customer_id if new_customer.customer_id is not None else None),
         ("c_first_name = ?", first_name if first_name is not None else None),
          ("c_last_name = ?", last_name if last_name is not None else None),
           ("c_email_address = ?", new_customer.email if new_customer.email is not None else None)
    ], "", ", ")

    # Do not edit if no relevant attributes are found
    if query:
        cur.execute(f"UPDATE customer SET {query} WHERE c_customer_id = ?",
                values + [original_customer_id])

    # Update customer_address table with corresponding address, since the customer's address is stored in a separate table
    if new_customer.address is not None:
        street_number, street_name, city, state, zipcode = parse_address(new_customer.address)
        cur.execute("UPDATE customer_address SET "
                    "ca_street_number = ?,"
                    "ca_street_name = ?,"
                    "ca_city = ?,"
                    "ca_state = ?,"
                    "ca_zip = ? "
                    "WHERE ca_address_sk = (SELECT c_current_addr_sk FROM customer WHERE c_customer_id = ?)",
                    (street_number, street_name, city, state, zipcode, original_customer_id))


def rent_item(item_id: str = None, customer_id: str = None):
    """
    item_id - A string containing the Item ID for the item being rented.
    customer_id - A string containing the customer id of the customer renting the item.
    """
    cur.execute("INSERT INTO rental VALUES (?, ?, CURRENT_DATE(), DATE_ADD(CURRENT_DATE(), INTERVAL 14 DAY))",
                (item_id, customer_id))


def waitlist_customer(item_id: str = None, customer_id: str = None) -> int:
    """
    Returns the customer's new place in line.
    """
    cur.execute("INSERT INTO waitlist VALUES (?, ?, ?)",
                (item_id, customer_id, line_length(item_id) + 1))

    return place_in_line(item_id, customer_id)


def update_waitlist(item_id: str = None):
    """
    Removes person at position 1 and shifts everyone else down by 1.
    """
    cur.execute("DELETE FROM waitlist WHERE place_in_line = 1 AND item_id = ?", (item_id,))
    cur.execute("UPDATE waitlist SET place_in_line = place_in_line - 1 WHERE item_id = ?", (item_id,))


def return_item(item_id: str = None, customer_id: str = None):
    """
    Moves a rental from rental to rental_history with return_date = today.
    """
    cur.execute(
        "INSERT INTO rental_history SELECT item_id, customer_id, rental_date, due_date, CURRENT_DATE() FROM rental "
        "WHERE item_id = ? AND customer_id = ?",
        (item_id, customer_id))

    cur.execute("DELETE FROM rental WHERE item_id = ? AND customer_id = ?", (item_id, customer_id))


def grant_extension(item_id: str = None, customer_id: str = None):
    """
    Adds 14 days to the due_date.
    """
    cur.execute("UPDATE rental SET due_date = DATE_ADD(due_date, INTERVAL 14 DAY) WHERE item_id = ? AND customer_id = ?",
                (item_id, customer_id))


def get_filtered_items(filter_attributes: Item = None,
                       use_patterns: bool = False,
                       min_price: float = -1,
                       max_price: float = -1,
                       min_start_year: int = -1,
                       max_start_year: int = -1) -> list[Item]:
    """
    Returns a list of Item objects matching the filters.
    """

    eq_op = "LIKE" if use_patterns else "="

    # Sets attributes of filter_attributes to None to work with build_query
    if filter_attributes is None:
        filter_attributes = Item()

    # Use TRIM because fields may contain padded spaces
    query, values = build_query([
        (f"TRIM(i_item_id) {eq_op} ?",          filter_attributes.item_id if filter_attributes.item_id is not None else None),
        (f"TRIM(i_product_name) {eq_op} ?",     filter_attributes.product_name if filter_attributes.product_name is not None else None),
        (f"TRIM(i_brand) {eq_op} ?",            filter_attributes.brand if filter_attributes.brand is not None else None),
        (f"TRIM(i_category) {eq_op} ?",         filter_attributes.category if filter_attributes.category is not None else None),
        (f"TRIM(i_manufact) {eq_op} ?",         filter_attributes.manufact if filter_attributes.manufact is not None else None),
        ("i_current_price = ?",                 filter_attributes.current_price if filter_attributes.current_price != -1 and min_price == -1 and max_price == -1 else None),
        ("YEAR(i_rec_start_date) = ?",          filter_attributes.start_year if filter_attributes.start_year != -1 and min_start_year == -1 and max_start_year == -1 else None),
        ("i_current_price >= ?",                min_price if min_price != -1 else None),
        ("i_current_price <= ?",                max_price if max_price != -1 else None),
        ("YEAR(i_rec_start_date) >= ?",         min_start_year if min_start_year != -1 else None),
        ("YEAR(i_rec_start_date) <= ?",         max_start_year if max_start_year != -1 else None),
        ("i_num_owned = ?",                     filter_attributes.num_owned if filter_attributes.num_owned != -1 else None)])

    cur.execute(f"SELECT * FROM item {query}", values)

    # Convert SQL query results to model
    # Need to strip char fields because of padding whitespace
    return [Item(
                item_id=        i_item_id and i_item_id.strip(),
                product_name=   i_product_name and i_product_name.strip(),
                brand=          i_brand and i_brand.strip(),
                category=       i_category and i_category.strip(),
                manufact=       i_manufact and i_manufact.strip(),
                current_price=  i_current_price,
                start_year=     i_rec_start_date and i_rec_start_date.year,
                num_owned=      i_num_owned)
            for _, i_item_id, i_rec_start_date, i_product_name, i_brand, _, i_category, i_manufact, i_current_price, i_num_owned in cur.fetchall()]



def get_filtered_customers(filter_attributes: Customer = None, use_patterns: bool = False) -> list[Customer]:
    """
    Returns a list of Customer objects matching the filters.
    """
    eq_op = "LIKE" if use_patterns else "="

    if filter_attributes is None:
        filter_attributes = Customer()

    # Reminder: filter_attributes.name and filter_attributes.address is filter, not actual name/address
    query, values = build_query([
        (f"TRIM(c_customer_id) {eq_op} ?",    filter_attributes.customer_id if filter_attributes.customer_id is not None else None),
        (f"CONCAT(TRIM(c_first_name), ' ', TRIM(c_last_name)) {eq_op} ?", filter_attributes.name if filter_attributes.name is not None else None),
        (f"TRIM(c_email_address) {eq_op} ?",  filter_attributes.email if filter_attributes.email is not None else None),
        (f"CONCAT(TRIM(ca_street_number), ' ', TRIM(ca_street_name), ', ', TRIM(ca_city), ', ', TRIM(ca_state), ' ', TRIM(ca_zip)) {eq_op} ?", filter_attributes.address if filter_attributes.address is not None else None),
        ])

    # Separate conditional b/c the customer's address is not stored in the customer table but instead is a foreign key that
    # points to the customer's address in the customer_address table
    if filter_attributes.address is not None:
        cur.execute(f"SELECT * FROM customer c JOIN customer_address ca ON c.c_current_addr_sk = ca.ca_address_sk {query}", values)
        return [Customer(
                    customer_id=    c_customer_id and c_customer_id.strip(),
                    name=           c_first_name and c_last_name and f"{c_first_name} {c_last_name}".strip(),
                    email=          c_email_address and c_email_address.strip(),
                    address=        f"{ca_street_number} {ca_street_name}, {ca_city}, {ca_state} {ca_zip}"
            )
            for _, c_customer_id, c_first_name, c_last_name, c_email_address, _, _, ca_street_number, ca_street_name, ca_city, ca_state, ca_zip in cur.fetchall()]
    else:
        cur.execute(f"SELECT * FROM customer {query}", values)
        return [Customer(
                    customer_id=   c_customer_id and c_customer_id.strip(),
                    name=          c_first_name and c_last_name and f"{c_first_name.strip()} {c_last_name.strip()}",
                    email=         c_email_address and c_email_address.strip())
                for _, c_customer_id, c_first_name, c_last_name, c_email_address, _ in cur.fetchall()]

def get_filtered_rentals(filter_attributes: Rental = None,
                         min_rental_date: str = None,
                         max_rental_date: str = None,
                         min_due_date: str = None,
                         max_due_date: str = None) -> list[Rental]:
    """
    Returns a list of Rental objects matching the filters.
    """

    if filter_attributes is None:
        filter_attributes = Rental()

    query, values = build_query([
        (f"TRIM(item_id) = ?", filter_attributes.item_id if filter_attributes.item_id is not None else None),
        (f"TRIM(customer_id) = ?", filter_attributes.customer_id if filter_attributes.customer_id is not None else None),
        (f"rental_date = ?", filter_attributes.rental_date if filter_attributes.rental_date is not None and min_rental_date is None and max_rental_date is None else None),
        (f"rental_date >= ?", min_rental_date if min_rental_date is not None else None),
        (f"rental_date <= ?", max_rental_date if max_rental_date is not None else None),
        (f"due_date = ?", filter_attributes.due_date if filter_attributes.due_date is not None and min_due_date is None and max_due_date is None else None),
        (f"due_date >= ?", min_due_date if min_due_date is not None else None),
        (f"due_date <= ?", max_due_date if max_due_date is not None else None),
        ])

    cur.execute(f"SELECT * FROM rental {query}", values)

    # Stringify dates because they are returned as datetime objects
    return [Rental(
        item_id=item_id and item_id.strip(),
        customer_id=customer_id and customer_id.strip(),
        rental_date= rental_date and str(rental_date),
        due_date=due_date and str(due_date)
        )
        for item_id, customer_id, rental_date, due_date in cur.fetchall()]


def get_filtered_rental_histories(filter_attributes: RentalHistory = None,
                                  min_rental_date: str = None,
                                  max_rental_date: str = None,
                                  min_due_date: str = None,
                                  max_due_date: str = None,
                                  min_return_date: str = None,
                                  max_return_date: str = None) -> list[RentalHistory]:
    """
    Returns a list of RentalHistory objects matching the filters.
    """
    if filter_attributes is None:
        filter_attributes = RentalHistory()

    query, values = build_query([
        (f"TRIM(item_id) = ?",        filter_attributes.item_id if filter_attributes.item_id is not None else None),
        (f"TRIM(customer_id) = ?",    filter_attributes.customer_id if filter_attributes.customer_id is not None else None),
        (f"rental_date = ?",    filter_attributes.rental_date if filter_attributes.rental_date is not None and min_rental_date is None and max_rental_date is None else None),
        (f"rental_date >= ?",   min_rental_date if min_rental_date is not None else None),
        (f"rental_date <= ?",   max_rental_date if max_rental_date is not None else None),
        (f"due_date = ?",       filter_attributes.due_date if filter_attributes.due_date is not None and min_due_date is None and max_due_date is None else None),
        (f"due_date >= ?",      min_due_date if min_due_date is not None else None),
        (f"due_date <= ?",      max_due_date if max_due_date is not None else None),
        (f"return_date = ?",    filter_attributes.return_date if filter_attributes.return_date is not None and min_return_date is None and max_return_date is None else None),
        (f"return_date >= ?",   min_return_date if min_return_date is not None else None),
        (f"return_date <= ?",   max_return_date if max_return_date is not None else None),
    ])

    cur.execute(f"SELECT * FROM rental_history {query}", values)

    return [RentalHistory(
        item_id=    item_id and item_id.strip(),
        customer_id=customer_id and customer_id.strip(),
        rental_date=rental_date and str(rental_date),
        due_date=   due_date and str(due_date),
        return_date=return_date and str(return_date),
    )
        for item_id, customer_id, rental_date, due_date, return_date in cur.fetchall()]



def get_filtered_waitlist(filter_attributes: Waitlist = None,
                          min_place_in_line: int = -1,
                          max_place_in_line: int = -1) -> list[Waitlist]:
    """
    Returns a list of Waitlist objects matching the filters.
    """
    if filter_attributes is None:
        filter_attributes = Waitlist()

    query, values = build_query([
        (f"TRIM(item_id) = ?",        filter_attributes.item_id if filter_attributes.item_id is not None else None),
        (f"TRIM(customer_id) = ?",    filter_attributes.customer_id if filter_attributes.customer_id is not None else None),
        (f"place_in_line = ?",        filter_attributes.place_in_line if filter_attributes.place_in_line is not None and min_place_in_line == -1 and max_place_in_line == -1 else None),
        (f"place_in_line >= ?",       min_place_in_line if min_place_in_line != -1 else None),
        (f"place_in_line <= ?",       max_place_in_line if max_place_in_line != -1 else None),
    ])

    cur.execute(f"SELECT * FROM waitlist {query}", values)

    return [Waitlist(
        item_id=        item_id and item_id.strip(),
        customer_id=    customer_id and customer_id.strip(),
        place_in_line=  line_place)
        for item_id, customer_id, line_place in cur.fetchall()]


def number_in_stock(item_id: str = None) -> int:
    """
    Returns num_owned - active rentals. Returns -1 if item doesn't exist.
    """

    cur.execute("SELECT i_num_owned FROM item WHERE i_item_id = ?", (item_id,))
    row = cur.fetchone()
    if row is None: return -1
    num_owned = row[0]

    cur.execute("SELECT COUNT(*) FROM rental WHERE item_id = ?", (item_id,))
    active_rentals = cur.fetchone()[0]

    return num_owned - active_rentals


def place_in_line(item_id: str = None, customer_id: str = None) -> int:
    """
    Returns the customer's place_in_line, or -1 if not on waitlist.
    """
    cur.execute("SELECT place_in_line FROM waitlist WHERE item_id = ? AND customer_id = ?", (item_id, customer_id))
    row = cur.fetchone()
    return row[0] if row is not None else -1


def line_length(item_id: str = None) -> int:
    """
    Returns how many people are on the waitlist for this item.
    """
    cur.execute("SELECT COUNT(*) FROM waitlist WHERE item_id = ?", (item_id,))
    return cur.fetchone()[0]


def save_changes():
    """
    Commits all changes made to the db.
    """
    conn.commit()


def close_connection():
    """
    Closes the cursor and connection.
    """
    cur.close()
    conn.close()
