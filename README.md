
# Shopy

**A Romanian voice-powered shopping assistant that lets you browse products, ask questions, build your cart, and place orders using natural language.**

Shopy is an AI-powered shopping assistant built as an installable Progressive Web App (PWA), designed primarily for iPhone. Instead of navigating through traditional product categories and filters, users can simply tell the assistant what they are looking for in Romanian.

The assistant searches the store catalog, retrieves relevant product information, answers questions, and guides users through the shopping and checkout experience.

## Features

- **Voice Shopping** – Search for products and interact with the assistant using natural Romanian speech.
- **AI-Powered Product Discovery** – Find relevant products using semantic and full-text search.
- **Product Information** – Ask questions about product descriptions, specifications, reviews, and store policies.
- **Smart Recommendations** – Discover products based on search relevance and saved preferences.
- **Shopping Cart** – Add, update, and remove products through natural language.
- **Secure Checkout** – Review order details and confirm purchases using biometric authentication.
- **Payment Integration** – Secure card management and payments through Stripe.
- **Progressive Web App** – Installable on iPhone through Safari, with desktop browser support.
- **Admin Dashboard** – Manage products, inventory, conversations, orders, and search indexing.

## Tech Stack

| Component | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI, Pydantic |
| Database | PostgreSQL, pgvector |
| AI / LLM | Anthropic Claude |
| Embeddings | OpenAI |
| Speech-to-Text | OpenAI |
| Text-to-Speech | Azure AI Speech |
| Authentication | JWT, Argon2id, WebAuthn |
| Payments | Stripe |
| Object Storage | MinIO / Cloudflare R2 |
| Email | Mailpit / Resend |
| Infrastructure | Docker, Docker Compose |
| Testing | Pytest, Vitest |

## Architecture

Shopy uses a client-server architecture with a separate background worker for product indexing.

```mermaid
flowchart TD
    A["React PWA"] <-->|"REST API / WebSocket"| B["FastAPI Backend"]

    B <--> C[("PostgreSQL + pgvector")]
    B --> D["AI Agent"]
    D <--> E["Claude LLM"]
    D --> F["Hybrid Product Search"]

    F <--> C

    B <--> G["OpenAI STT / Embeddings"]
    B <--> H["Azure AI Speech"]
    B <--> I["Stripe"]
    B <--> J["MinIO / R2"]

    C --> K["Background Worker"]
    K --> G
```

### How It Works

1. The user makes a request using voice or text.
2. Speech is transcribed into Romanian text.
3. The AI agent interprets the request and selects the appropriate tools.
4. The backend retrieves relevant information using hybrid search.
5. The assistant generates a response grounded in verified store data.
6. The response is displayed and, when voice is enabled, converted into speech.
7. Shopping and checkout operations are handled by the backend.

## Key Technical Decisions

### Hybrid Search

Product discovery combines PostgreSQL full-text search with vector similarity using pgvector.

- Romanian full-text search with diacritic normalization.
- Semantic search using OpenAI embeddings.
- Reciprocal Rank Fusion (RRF) to combine search results.
- Structured SQL filters for attributes, brands, categories, prices, and stock.

### AI Grounding and Reliability

The assistant is designed to answer exclusively using retrieved and verified information.

- Product names and references are validated against database results.
- Prices, stock, and order totals are calculated by the backend.
- An output guard prevents unsupported product information and invented prices.
- Prompt injection attempts are handled through restricted tool access and validation.

### Secure Order Confirmation

Order placement follows a server-side state machine.

- Every order requires explicit user confirmation.
- Ambiguous voice confirmations are not treated as approval.
- WebAuthn binds biometric confirmation to the exact order proposal.
- Stripe handles payment processing without exposing card details to the backend.

### Incremental Indexing

A dedicated background worker handles product indexing.

When a product or its descriptive information changes, only the affected content is queued for reindexing. Unchanged content does not trigger unnecessary embedding requests.

## Project Structure

```text
shopy/
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── indexing/
│   │   ├── models/
│   │   ├── orders/
│   │   ├── payments/
│   │   ├── schemas/
│   │   ├── search/
│   │   ├── usage/
│   │   └── voice/
│   ├── migrations/
│   ├── seed/
│   ├── tests/
│   └── worker/
├── web/
│   └── src/
│       ├── admin/
│       ├── app/
│       ├── components/
│       └── lib/
├── docker/
│   └── db/
│       └── init/
├── docs/
├── evals/
├── docker-compose.yml
├── .env.example
├── Makefile
└── README.md
```

## Getting Started

### Prerequisites

Make sure you have the following installed:

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/Sergiu1809/shopy.git
cd shopy
```

### 2. Configure Environment Variables

Create your local environment file:

```bash
cp .env.example .env
```

On Windows PowerShell, you can use:

```powershell
Copy-Item .env.example .env
```

Configure the required environment variables in `.env`, including:

- Database credentials and JWT secret.
- Anthropic API key.
- OpenAI API key.
- Azure Speech credentials.
- Stripe test-mode keys.
- Seed account passwords.

Never commit your `.env` file or expose API keys.

### 3. Start the Application

Build and start the services:

```bash
docker compose up --build
```

Docker Compose starts the following services:

| Service | Address |
|---|---|
| Frontend | http://localhost:5173 |
| Backend API | http://localhost:8000 |
| API Documentation | http://localhost:8000/docs |
| Mailpit | http://localhost:8025 |
| MinIO | http://localhost:9000 |

PostgreSQL, the background worker, and storage services are also started automatically.

### 4. Seed the Database

In a separate terminal, run:

```bash
make seed
```

This initializes the database with the demo catalog and accounts.

Alternatively:

```bash
docker compose run --rm api python -m seed.seed
```

### 5. Access the Application

Once the services are running:

- Open http://localhost:5173 to access the frontend.
- Open http://localhost:8000/docs to explore the REST API.
- Open http://localhost:8025 to access the local email testing interface.

For iPhone testing, the application must be accessible through HTTPS. A secure tunnel can be used during local development.

## Development

The project uses Docker Compose to manage its development environment.

Useful commands:

```bash
# Start all services
docker compose up

# Rebuild and start services
docker compose up --build

# Stop all services
docker compose down

# View service logs
docker compose logs -f

# Seed the database
make seed

# Trigger a full product reindex
make reindex
```

## Security

Security is an important part of Shopy's architecture.

- Passwords are hashed using Argon2id.
- JWT-based authentication with rotating refresh tokens.
- Server-side role-based authorization.
- WebAuthn biometric verification for order confirmation.
- Stripe tokenization for payment information.
- Input validation using Pydantic.
- Protection against prompt injection and unsupported AI-generated information.
- Environment-based secret management.

## License

This project is currently developed as a personal project.
