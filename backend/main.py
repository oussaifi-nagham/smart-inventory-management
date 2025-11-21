from fastapi import FastAPI, HTTPException, Query
from cachetools import TTLCache
from fuzzywuzzy import fuzz
from fuzzywuzzy import process
from fastapi.middleware.cors import CORSMiddleware
import requests
import json

cache = TTLCache(maxsize=100, ttl=3600)
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_WC_API_URL = "https://amedgroupe.tn/wp-json/wc/v3"
CONSUMER_KEY = "ck_67bf82a2aae3a9184f41baae6b9f25e582139f66"
CONSUMER_SECRET = "cs_c0c037e78fb45c51ebe60a7114badbe59a0f1a03"

def fetch_woocommerce_data(endpoint, per_page=100):
    cache_key = f"{endpoint}_all"

    if cache_key in cache:
        return cache[cache_key]

    all_data = []
    page = 1

    while True:
        url = f"{BASE_WC_API_URL}/{endpoint}?per_page={per_page}&page={page}"
        try:
            response = requests.get(url, auth=(CONSUMER_KEY, CONSUMER_SECRET))
            if response.status_code == 200:
                data = response.json()
                if not data:
                    break
                all_data.extend(data)
                total_products = response.headers.get('X-WP-Total')
                total_pages = response.headers.get('X-WP-TotalPages')
                if page >= int(total_pages):
                    break
                page += 1
            else:
                raise HTTPException(status_code=response.status_code, detail=f"Failed to fetch {endpoint}")
        except requests.RequestException as e:
            raise HTTPException(status_code=500, detail=f"Error fetching {endpoint}: {str(e)}")

    cache[cache_key] = all_data
    return all_data


@app.get("/")
def read_root():
    return {"message": "Welcome to the AI bot API!"}


@app.get("/products")
def get_products(unique: bool = Query(False)):
    products = fetch_woocommerce_data("products")

    if unique:
        unique_products = { (product.get("sku", "").strip(), product.get("name", "").strip()): product for product in products }
        return list(unique_products.values())
    else:
        return products

@app.get("/orders")
def get_orders():
    return fetch_woocommerce_data("orders")


@app.get("/stock-status")
def get_stock_status(low_stock_threshold: int = 5):
    products = fetch_woocommerce_data("products")
    out_of_stock_products = []
    low_stock_products = []

    for product in products:
        stock_quantity = product.get("stock_quantity", 0)

        if stock_quantity == 0:
            out_of_stock_products.append(product)
        elif stock_quantity < low_stock_threshold and stock_quantity > 0:
            low_stock_products.append(product)

    return {
        "out_of_stock": out_of_stock_products,
        "low_stock": low_stock_products
    }

known_stock_questions = [
    "what product is out of stock",
    "which product is out of stock",
    "which product is low on stock",
    "what product is low on stock",
    "low stock products",
    "out of stock products"
]

known_questions = [
    "how many products in the store",
    "how many products are there",
    "total number of products",
    "product count in the store",
    "how many items in the store",
    "how many orders in the store",
    "how many orders are there",
    "total number of orders",
    "order count in the store",
    "how many items in orders"
]

known_greetings = [
    "hi",
    "hello",
    "hey",
    "hi there",
    "hello there",
    "hey there",
    "greetings",
    "howdy"
]

def find_best_product_match(question, products):
    product_names = [p["name"] for p in products]
    best_match, score = process.extractOne(question, product_names)
    
    if score > 70:
        for product in products:
            if product["name"] == best_match:
                return product
    return None

def ask_mistral(question, products, orders, user="Unknown User"):
    try:
        question_lower = question.strip().lower()

        if any(stock_question in question_lower for stock_question in known_stock_questions):
            stock_status = get_stock_status()
            out_of_stock = stock_status['out_of_stock']
            low_stock = stock_status['low_stock']

            out_of_stock_products = [p['name'] for p in out_of_stock]
            low_stock_products = [p['name'] for p in low_stock]

            response = "Out of stock products:\n"
            response += "\n".join(out_of_stock_products) if out_of_stock_products else "None\n"
            response += "\nLow stock products:\n"
            response += "\n".join(low_stock_products) if low_stock_products else "None\n"
            return response

        if "who am i" in question_lower:
            return f"You are {user}."

        if any(greeting in question_lower for greeting in known_greetings):
            return "Hi there! I'm StockBot, your assistant for stock management. How can I help you today?"

        matched_question, score = process.extractOne(question_lower, known_questions)
        if score > 80:
            if "product" in matched_question:
                return f"There are {len(products)} products listed in the store."
            elif "order" in matched_question:
                return f"There have been {len(orders)} orders placed."

        if "most expensive" in question_lower:
            most_expensive_product = max(products, key=lambda p: float(p.get("price", 0)), default=None)
            if most_expensive_product:
                return (
                    f"The most expensive product is {most_expensive_product['name']} "
                    f"with a price of {most_expensive_product.get('price', 'N/A')}"
                )
            return "Could not find the most expensive product."

        if "cheapest" in question_lower:
            cheapest_product = min(products, key=lambda p: float(p.get("price", 0)), default=None)
            if cheapest_product:
                return (
                    f"The cheapest product is {cheapest_product['name']} "
                    f"with a price of {cheapest_product.get('price', 'N/A')}"
                )
            return "Could not find the cheapest product."

        best_match = find_best_product_match(question_lower, products)
        if best_match:
            return (
                f"Product: {best_match['name']}\n"
                f"Price: {best_match.get('price', 'Not available')}\n"
                f"Stock: {best_match.get('stock_quantity', 'Unknown')}\n"
                f"SKU: {best_match.get('sku', 'N/A')}\n"
                f"Category: {', '.join([cat['name'] for cat in best_match.get('categories', [])])}"
            )

        prompt = (f"""
        You are an AI assistant for stock management named StockBot.

        Current user: {user}

        Products:
        {chr(10).join([f"- {p['name']}: Price {p.get('price', 'No price')}, Stock {p.get('stock_quantity', 'Unknown')}" for p in products])}

        Orders:
        {len(orders)} orders placed.

        User question: {question}
        """)

        cache_key = f"mistral_response_{user}_{question}"
        if cache_key in cache:
            return cache[cache_key]

        response = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "mistral", "prompt": prompt},
            stream=True
        )

        response_text = ""
        for line in response.iter_lines():
            if line:
                try:
                    json_line = json.loads(line)
                    response_text += json_line.get("response", "")
                except json.JSONDecodeError:
                    continue

        if response_text:
            cache[cache_key] = response_text.strip()
            return response_text.strip()
        else:
            return "No response from AI."
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI error: {str(e)}")



def ask_mistral(question, user="Unknown User", tasks=None):
    try:
        question_lower = question.strip().lower()

        known_greetings = [
            "hi", "hello", "hey", "hi there", "hello there", "hey there", "greetings", "howdy"
        ]

        if any(greet in question_lower for greet in known_greetings):
            return f"Hi {user}! I'm KikiBot, your task assistant. How can I help you today?"

        if "who am i" in question_lower:
            return f"You are {user}."

        # Filter out trashed tasks
        valid_tasks = [t for t in tasks or [] if not t.get("trashed", False)]

        task_context = "\n".join([
            f"- {t['title']} | Due: {t['due_date']} | Category: {t['category']} | "
            f"{'✅ Completed' if t['completed'] else '❌ Pending'} | Priority: {t['priority']}"
            for t in valid_tasks
        ])

        prompt = f"""
You are KikiBot, a helpful AI assistant that helps users manage their personal tasks.

User: {user}
User question: {question}

Current tasks:
{task_context}

Respond helpfully, briefly, and based on the task context above.
"""

        cache_key = f"mistral_response_{user}_{question}"
        if cache_key in cache:
            return cache[cache_key]

        response = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "mistral", "prompt": prompt, "stream": False}
        )

        data = response.json()
        response_text = data.get("response", "").strip()

        if response_text:
            cache[cache_key] = response_text
            return response_text
        return "Sorry, I couldn't find a helpful answer."
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI error: {str(e)}")




class ChatRequest(BaseModel):
    user: str
    question: str

@app.post("/chat")
async def chat(request: ChatRequest):
    try:
        tasks = load_tasks_from_file()
        response_text = ask_mistral(request.question, user=request.user, tasks=tasks)
        return {"response": response_text}
    except Exception as e:
        return {"response": f"Error processing the question: {str(e)}"}