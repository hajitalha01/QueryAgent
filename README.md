# QueryAgent
### An Agentic Natural-Language Business Analytics System

QueryAgent is an AI-powered business analytics system designed to help non-technical users interact with databases using natural language instead of writing SQL queries manually.

Users can connect their PostgreSQL databases, ask questions in plain English, and receive meaningful data results, explanations, and interactive dashboards.

The goal is to make business data analysis easier, faster, and more accessible through Agentic AI.

---

## 🚀 Project Overview

Traditional business intelligence tools often require users to understand SQL queries, database structures, or complex reporting interfaces.

QueryAgent aims to simplify this process through an intelligent AI agent that understands user questions, identifies relevant database information, generates and validates SQL queries, and presents the results in an understandable format.

### Key Features

- **Natural Language Querying:** Ask questions about business data using plain English.
- **AI-Powered SQL Generation:** Convert natural language questions into SQL queries.
- **Database Schema Understanding:** Identify relevant tables, columns, and relationships.
- **Query Refinement:** Improve and clarify user questions before SQL generation.
- **SQL Validation & Security:** Validate generated queries and enforce read-only database access.
- **Data Analysis:** Execute queries and analyze returned results.
- **AI-Generated Explanations:** Understand query results through simple explanations.
- **Interactive Dashboards:** Generate visual dashboards and charts when requested.
- **Conversation History:** Maintain previous conversations and support follow-up questions.
- **Voice Input:** Allow users to submit questions using voice.

---

## 🏗️ System Architecture

QueryAgent follows a single-agent architecture with specialized internal processing modules.

### Main Processing Pipeline

1. Database Connection
2. Schema Extraction & Understanding
3. Natural Language Question Understanding
4. Query Refinement
5. Relevant Schema Selection
6. SQL Query Generation
7. SQL Validation & Security
8. Query Execution
9. Result Analysis
10. AI-Generated Explanation
11. Dashboard & Visualization (When Requested)

---

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML5, CSS3, JavaScript |
| Charts & Visualization | Chart.js |
| Icons | Lucide |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| AI / LLM | Qwen2.5-Coder |
| Embeddings | Sentence Transformers |
| Architecture | Single-Agent Architecture |

---

## 📂 Project Structure

```text
QueryAgent/
│
├── frontend/
│   ├── pages/
│   ├── css/
│   │   ├── base/
│   │   ├── components/
│   │   ├── pages/
│   │   └── responsive/
│   │
│   └── js/
│       ├── shared/
│       ├── pages/
│       └── services/
│
├── backend/                 # Planned backend
│
├── README.md
└── .gitignore
```

---

## 🎯 Project Objectives

- Enable non-technical users to analyze business data without SQL knowledge.
- Develop an intelligent natural-language-to-SQL workflow.
- Improve query accuracy through schema-aware query generation and refinement.
- Ensure secure and controlled database access.
- Present business insights through explanations and interactive visualizations.
- Support conversational follow-up questions.

---

## 📈 Development Roadmap

- [x] Frontend UI development
- [x] Core frontend pages and navigation
- [ ] Database connection implementation
- [ ] Database schema extraction
- [ ] Intelligent question understanding
- [ ] Query refinement and schema selection
- [ ] SQL generation and validation
- [ ] Secure query execution
- [ ] AI-powered result explanations
- [ ] Interactive dashboard generation
- [ ] Conversation history and follow-up queries
- [ ] Voice input integration
- [ ] System testing and evaluation

---

## 🎓 Academic Project

**Project Name:** QueryAgent

**Project Title:** An Agentic Natural-Language Business Analytics System

**Department:** Computer Science

**Institute:** Sir Syed CASE Institute of Technology

**Project Type:** Final Year Project (FYP)

---

## 📌 Project Status

QueryAgent is currently under active development. The frontend interface has been developed, while backend services and AI-powered database interaction are part of the ongoing implementation.

---

## 📄 License

This project is developed for academic and educational purposes.
