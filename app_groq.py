from flask import Flask, request, jsonify
from flask_cors import CORS
import mysql.connector
from mysql.connector import Error
import re
from datetime import datetime
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Install groq: pip install groq
from groq import Groq

app = Flask(__name__)
CORS(app)

# Database Configuration
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'user': os.getenv('DB_USER', 'root'),
    'password': os.getenv('DB_PASSWORD', 'root'), 
    'database': os.getenv('DB_NAME', 'ecommerce_chatbot')
}

# Get free API key from https://console.groq.com/
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
try:
    groq_client = Groq(api_key=GROQ_API_KEY)
except:
    groq_client = None

print(f"Groq Client initialized: {groq_client is not None}")

def get_db_connection():
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        return connection
    except Error as e:
        print(f"Database connection error: {e}")
        return None

def classify_intent(message):
    message_lower = message.lower()
    
    intents = {
        'order_status': ['order status', 'track', 'where is', 'tracking', 'shipment', 'order #'],
        'return_policy': ['return', 'refund', 'exchange', 'send back'],
        'product_recommendation': ['recommend', 'suggest', 'looking for', 'need', 'want to buy'],
        'shipping': ['shipping', 'delivery', 'how long', 'when will'],
        'payment': ['payment', 'pay', 'credit card', 'paypal'],
        'cancel_order': ['cancel', 'cancellation'],
        'product_info': ['price', 'stock', 'available', 'product', 'item'],
        'greeting': ['hello', 'hi', 'hey', 'good morning', 'good afternoon'],
        'help': ['help', 'support', 'contact', 'assist']
    }
    
    for intent, keywords in intents.items():
        if any(keyword in message_lower for keyword in keywords):
            return intent
    
    return 'general'

def get_order_status(customer_email=None, order_id=None):
    conn = get_db_connection()
    if not conn:
        return "Sorry, I'm having trouble connecting to the database."
    
    try:
        cursor = conn.cursor(dictionary=True)
        
        if order_id:
            query = """
                SELECT o.order_id, o.status, o.order_date, o.total_amount, 
                       o.tracking_number, c.name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE o.order_id = %s
            """
            cursor.execute(query, (order_id,))
        elif customer_email:
            query = """
                SELECT o.order_id, o.status, o.order_date, o.total_amount, 
                       o.tracking_number, c.name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE c.email = %s
                ORDER BY o.order_date DESC
                LIMIT 3
            """
            cursor.execute(query, (customer_email,))
        else:
            return "Please provide your order ID or email address to check order status."
        
        orders = cursor.fetchall()
        
        if not orders:
            return "No orders found. Please check your order ID or email address."
        
        response = "Here are your order details:\n\n"
        for order in orders:
            response += f"Order #{order['order_id']}\n"
            response += f"Status: {order['status']}\n"
            response += f"Date: {order['order_date'].strftime('%Y-%m-%d')}\n"
            response += f"Amount: ${order['total_amount']}\n"
            if order['tracking_number']:
                response += f"Tracking: {order['tracking_number']}\n"
            response += "\n"
        
        return response
        
    except Error as e:
        return f"Error retrieving order information: {e}"
    finally:
        cursor.close()
        conn.close()

def get_product_recommendations(category=None, max_price=None):
    conn = get_db_connection()
    if not conn:
        return "Sorry, I'm having trouble connecting to the database."
    
    try:
        cursor = conn.cursor(dictionary=True)
        
        if category:
            query = """
                SELECT name, category, price, description, rating, stock_quantity
                FROM products
                WHERE category LIKE %s AND stock_quantity > 0
                ORDER BY rating DESC
                LIMIT 5
            """
            cursor.execute(query, (f"%{category}%",))
        else:
            query = """
                SELECT name, category, price, description, rating, stock_quantity
                FROM products
                WHERE stock_quantity > 0
                ORDER BY rating DESC
                LIMIT 5
            """
            cursor.execute(query)
        
        products = cursor.fetchall()
        
        if not products:
            return "Sorry, no products found matching your criteria."
        
        response = "Here are my top recommendations:\n\n"
        for product in products:
            response += f"{product['name']}\n"
            response += f"Category: {product['category']}\n"
            response += f"Price: ${product['price']}\n"
            response += f"Rating: {product['rating']}/5.0\n"
            response += f"{product['description']}\n\n"
        
        return response
        
    except Error as e:
        return f"Error retrieving products: {e}"
    finally:
        cursor.close()
        conn.close()

def search_faq(query):
    conn = get_db_connection()
    if not conn:
        return None
    
    try:
        cursor = conn.cursor(dictionary=True)
        
        sql = """
            SELECT question, answer 
            FROM faqs 
            WHERE LOWER(question) LIKE %s 
               OR LOWER(keywords) LIKE %s
            LIMIT 3
        """
        search_term = f"%{query.lower()}%"
        cursor.execute(sql, (search_term, search_term))
        
        results = cursor.fetchall()
        return results
        
    except Error as e:
        print(f"FAQ search error: {e}")
        return None
    finally:
        cursor.close()
        conn.close()

def generate_ai_response(message):
    """Generate response using Groq AI - MUCH FASTER than local models!"""
    if not groq_client:
        return "I'm not sure about that. Could you rephrase your question?"
    
    try:
        prompt = f"""You are a helpful e-commerce customer support agent. 
Answer the following customer question in a friendly, concise way (2-3 sentences max):

Customer: {message}

Support Agent:"""

        completion = groq_client.chat.completions.create(
             model="openai/gpt-oss-20b",  
            messages=[
                {
                    "role": "system",
                    "content": "You are a helpful e-commerce customer support assistant. Be concise, friendly, and helpful."
                },
                {
                    "role": "user",
                    "content": message
                }
            ],
            temperature=0.7,
            max_tokens=200,
            top_p=1,
            stream=False
        )
        
        return completion.choices[0].message.content.strip()
        
    except Exception as e:
        print(f"Groq API error: {e}")
        return "I apologize, but I'm having trouble processing that right now. Could you try rephrasing your question?"

def save_chat_history(customer_email, user_message, bot_response, intent):
    conn = get_db_connection()
    if not conn:
        return
    
    try:
        cursor = conn.cursor()
        
        cursor.execute("SELECT customer_id FROM customers WHERE email = %s", (customer_email,))
        result = cursor.fetchone()
        
        if result:
            customer_id = result[0]
        else:
            cursor.execute(
                "INSERT INTO customers (name, email) VALUES (%s, %s)",
                ('Guest User', customer_email)
            )
            customer_id = cursor.lastrowid
        
        cursor.execute(
            """INSERT INTO chat_history (customer_id, user_message, bot_response, intent) 
               VALUES (%s, %s, %s, %s)""",
            (customer_id, user_message, bot_response, intent)
        )
        
        conn.commit()
        
    except Error as e:
        print(f"Error saving chat history: {e}")
    finally:
        cursor.close()
        conn.close()

def generate_response(message, customer_email=None):
    intent = classify_intent(message)
    response = ""
    
    if intent == 'greeting':
        response = "Hello! Welcome to our E-Commerce Support. How can I help you today?\n\nI can assist with:\n• Order tracking\n• Product recommendations\n• Return policy\n• Shipping information\n• Payment methods\n• And more!"
    
    elif intent == 'order_status':
        order_id_match = re.search(r'#?(\d+)', message)
        order_id = order_id_match.group(1) if order_id_match else None
        response = get_order_status(customer_email, order_id)
    
    elif intent == 'return_policy':
        faqs = search_faq('return policy')
        if faqs:
            response = f"{faqs[0]['question']}\n\n{faqs[0]['answer']}"
        else:
            response = "We offer a 30-day return policy for all products. Items must be unused and in original packaging. Contact support to initiate a return."
    
    elif intent == 'product_recommendation':
        categories = ['electronics', 'sports', 'home', 'accessories']
        category = next((cat for cat in categories if cat in message.lower()), None)
        response = get_product_recommendations(category)
    
    elif intent == 'shipping':
        faqs = search_faq('shipping')
        if faqs:
            response = f"{faqs[0]['question']}\n\n{faqs[0]['answer']}"
        else:
            response = "Standard shipping takes 5-7 business days. Express shipping takes 2-3 business days. Free shipping on orders over $50."
    
    elif intent == 'payment':
        faqs = search_faq('payment')
        if faqs:
            response = f"{faqs[0]['question']}\n\n{faqs[0]['answer']}"
        else:
            response = "We accept all major credit cards (Visa, MasterCard, Amex), PayPal, and Apple Pay."
    
    elif intent == 'help':
        response = "I'm here to help! You can ask me about:\n\nOrder Status - Track your orders\nReturns & Refunds - Our return policy\nProduct Recommendations - Find what you need\nShipping Info - Delivery times\nPayment Methods - How to pay\n\nWhat would you like to know?"
    
    else:
        faqs = search_faq(message)
        if faqs:
            response = f"I found this information:\n\n{faqs[0]['answer']}\n\nDoes this answer your question?"
        else:
            # Use Groq AI for general responses - FAST!
            response = generate_ai_response(message)
    
    return response, intent

# API Routes

@app.route('/api/health', methods=['GET'])
def health_check():
    return jsonify({
        'status': 'healthy',
        'message': 'Server is running',
        'ai_enabled': groq_client is not None
    })

@app.route('/api/chat', methods=['POST'])
def chat():
    try:
        data = request.json
        message = data.get('message', '')
        customer_email = data.get('email', 'guest@example.com')
        
        if not message:
            return jsonify({'error': 'Message is required'}), 400
        
        bot_response, intent = generate_response(message, customer_email)
        save_chat_history(customer_email, message, bot_response, intent)
        
        return jsonify({
            'response': bot_response,
            'intent': intent,
            'timestamp': datetime.now().isoformat()
        })
        
    except Exception as e:
        print(f"Chat error: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/orders/<email>', methods=['GET'])
def get_orders(email):
    try:
        response = get_order_status(customer_email=email)
        return jsonify({'orders': response})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/products', methods=['GET'])
def get_products():
    try:
        category = request.args.get('category')
        response = get_product_recommendations(category)
        return jsonify({'products': response})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/chat-history/<email>', methods=['GET'])
def get_chat_history(email):
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'Database connection failed'}), 500
    
    try:
        cursor = conn.cursor(dictionary=True)
        query = """
            SELECT ch.user_message, ch.bot_response, ch.intent, ch.timestamp
            FROM chat_history ch
            JOIN customers c ON ch.customer_id = c.customer_id
            WHERE c.email = %s
            ORDER BY ch.timestamp DESC
            LIMIT 20
        """
        cursor.execute(query, (email,))
        history = cursor.fetchall()
        
        return jsonify({'history': history})
        
    except Error as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

if __name__ == '__main__':
    print("=" * 60)
    print("E-Commerce Chatbot Server (Groq-Powered)")
    print("=" * 60)
    
    if not groq_client:
        print("WARNING: Groq API key not configured!")
        print("Get your free API key from: https://console.groq.com/")
        print("Then update GROQ_API_KEY in .env file")
    else:
        print("Groq AI client initialized successfully!")
    
    print("\nMake sure:")
    print("MySQL server is running")
    print("Database 'ecommerce_chatbot' is set up")
    print(f"\nServer starting on http://localhost:{os.getenv('FLASK_PORT', 5000)}")
    print("=" * 60)
    
    app.run(
        debug=os.getenv('FLASK_DEBUG', 'True') == 'True',
        host=os.getenv('FLASK_HOST', '0.0.0.0'),
        port=int(os.getenv('FLASK_PORT', 5000))
    )