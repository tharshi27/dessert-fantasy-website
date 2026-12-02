import os, sqlite3
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
DB = os.path.join(os.path.dirname(__file__), "dessert_fantasy.db")

def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS customers(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            phone TEXT NOT NULL, password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS menu(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, description TEXT DEFAULT '',
            price REAL NOT NULL DEFAULT 0, available INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL, customer_name TEXT NOT NULL,
            phone TEXT NOT NULL, items TEXT NOT NULL, total REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'New',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS owners(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL
        );
        """)
        count = con.execute("SELECT COUNT(*) FROM menu").fetchone()[0]
        if count == 0:
            con.executemany("INSERT INTO menu(name,description,price,available) VALUES(?,?,?,1)", [
                ("Green Apple Mojito / Fizzy Cooler", "Refreshing green apple cooler", 120),
                ("Ice Cream Platter", "A delightful ice cream selection", 220),
                ("Pink Guava", "Pink guava dessert drink", 90),
                ("Blueberry Cheese", "Blueberry cheesecake dessert", 90),
                ("Scoop Cookie", "Ask owner for today's price", 0),
                ("Matilda", "Ask owner for today's price", 0),
                ("Chocolate Waffle", "Ask owner for today's price", 0),
                ("Fudgy Brownie Blast", "Ask owner for today's price", 0),
            ])
        # Create the first owner from environment variables, never hardcode a production password.
        owner_user = os.environ.get("OWNER_USERNAME")
        owner_pass = os.environ.get("OWNER_PASSWORD")
        if owner_user and owner_pass:
            exists = con.execute("SELECT id FROM owners WHERE username=?", (owner_user,)).fetchone()
            if not exists:
                con.execute("INSERT INTO owners(username,password_hash) VALUES(?,?)",
                            (owner_user, generate_password_hash(owner_pass)))

def customer_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if "customer_id" not in session:
            flash("Please login to continue.")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapped

def owner_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if "owner_id" not in session:
            return redirect(url_for("owner_login"))
        return f(*args, **kwargs)
    return wrapped

@app.route("/")
def home():
    with db() as con:
        items = con.execute("SELECT * FROM menu WHERE available=1 ORDER BY name").fetchall()
    return render_template("home.html", items=items)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name=request.form.get("name","").strip()
        email=request.form.get("email","").strip().lower()
        phone=request.form.get("phone","").strip()
        password=request.form.get("password","")
        if not all([name,email,phone,password]):
            flash("Please fill in all fields.")
        else:
            try:
                with db() as con:
                    con.execute("INSERT INTO customers(name,email,phone,password_hash) VALUES(?,?,?,?)",
                                (name,email,phone,generate_password_hash(password)))
                flash("Account created. Please login.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("This email is already registered.")
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email=request.form.get("email","").strip().lower()
        password=request.form.get("password","")
        with db() as con:
            user=con.execute("SELECT * FROM customers WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["customer_id"]=user["id"]
            session["customer_name"]=user["name"]
            session["phone"]=user["phone"]
            return redirect(url_for("home"))
        flash("Invalid email or password.")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/add/<int:item_id>", methods=["POST"])
def add_to_cart(item_id):
    with db() as con:
        item=con.execute("SELECT * FROM menu WHERE id=? AND available=1", (item_id,)).fetchone()
    if not item:
        flash("This item is not available today.")
    elif item["price"] <= 0:
        flash("This item needs a price. Please contact the shop.")
    else:
        cart=session.get("cart", {})
        key=str(item_id)
        cart[key]=int(cart.get(key,0))+1
        session["cart"]=cart
        flash("Added to cart.")
    return redirect(url_for("home"))

@app.route("/cart")
def cart():
    cart_data=[]
    total=0
    cart_items=session.get("cart",{})
    with db() as con:
        for item_id, qty in cart_items.items():
            item=con.execute("SELECT * FROM menu WHERE id=? AND available=1", (item_id,)).fetchone()
            if item:
                subtotal=item["price"]*int(qty)
                cart_data.append({"item":item,"qty":int(qty),"subtotal":subtotal})
                total+=subtotal
    return render_template("cart.html", cart_data=cart_data, total=total)

@app.route("/checkout", methods=["POST"])
@customer_required
def checkout():
    cart_items=session.get("cart",{})
    if not cart_items:
        flash("Your cart is empty.")
        return redirect(url_for("cart"))
    details=[]
    total=0
    with db() as con:
        for item_id, qty in cart_items.items():
            item=con.execute("SELECT * FROM menu WHERE id=? AND available=1", (item_id,)).fetchone()
            if not item or item["price"] <= 0:
                flash("An item in your cart is unavailable or has no price.")
                return redirect(url_for("cart"))
            qty=max(1,min(int(qty),50))
            subtotal=item["price"]*qty
            total+=subtotal
            details.append(f'{item["name"]} x{qty} = ₹{subtotal:.2f}')
        text="; ".join(details)
        con.execute("INSERT INTO orders(customer_id,customer_name,phone,items,total) VALUES(?,?,?,?,?)",
                    (session["customer_id"],session["customer_name"],session["phone"],text,total))
        order_id=con.execute("SELECT last_insert_rowid()").fetchone()[0]
    session["cart"]={}
    return render_template("thankyou.html", order_id=order_id, total=total)

@app.route("/my-orders")
@customer_required
def my_orders():
    with db() as con:
        orders=con.execute("SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC",
                           (session["customer_id"],)).fetchall()
    return render_template("my_orders.html", orders=orders)

@app.route("/owner/login", methods=["GET","POST"])
def owner_login():
    if request.method=="POST":
        username=request.form.get("username","")
        password=request.form.get("password","")
        with db() as con:
            owner=con.execute("SELECT * FROM owners WHERE username=?", (username,)).fetchone()
        if owner and check_password_hash(owner["password_hash"],password):
            session.clear()
            session["owner_id"]=owner["id"]
            return redirect(url_for("dashboard"))
        flash("Invalid owner login. Set OWNER_USERNAME and OWNER_PASSWORD before starting.")
    return render_template("owner_login.html")

@app.route("/owner")
@owner_required
def dashboard():
    with db() as con:
        orders=con.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
        menu=con.execute("SELECT * FROM menu ORDER BY name").fetchall()
        customers=con.execute("SELECT id,name,email,phone FROM customers ORDER BY id DESC").fetchall()
        sales=con.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE status='Completed'").fetchone()[0]
        today=con.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE status='Completed' AND date(created_at)=date('now','localtime')").fetchone()[0]
    return render_template("dashboard.html", orders=orders, menu=menu, customers=customers, sales=sales, today=today)

@app.route("/owner/menu/add", methods=["POST"])
@owner_required
def owner_add_menu():
    name=request.form.get("name","").strip()
    description=request.form.get("description","").strip()
    try: price=float(request.form.get("price","0"))
    except ValueError: price=-1
    if name and price>=0:
        with db() as con:
            con.execute("INSERT INTO menu(name,description,price,available) VALUES(?,?,?,1)",(name,description,price))
        flash("Menu item added.")
    else:
        flash("Enter a valid item name and price.")
    return redirect(url_for("dashboard"))

@app.route("/owner/menu/<int:item_id>/update", methods=["POST"])
@owner_required
def owner_update_menu(item_id):
    name=request.form.get("name","").strip()
    try: price=float(request.form.get("price","0"))
    except ValueError: price=-1
    available=1 if request.form.get("available")=="on" else 0
    if name and price>=0:
        with db() as con:
            con.execute("UPDATE menu SET name=?,price=?,available=? WHERE id=?",
                        (name,price,available,item_id))
        flash("Menu updated.")
    return redirect(url_for("dashboard"))

@app.route("/owner/order/<int:order_id>/status", methods=["POST"])
@owner_required
def update_order(order_id):
    status=request.form.get("status")
    if status in ["New","Accepted","Preparing","Ready","Completed","Cancelled"]:
        with db() as con:
            con.execute("UPDATE orders SET status=? WHERE id=?", (status,order_id))
    return redirect(url_for("dashboard"))

@app.route("/owner/logout")
def owner_logout():
    session.clear()
    return redirect(url_for("home"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
