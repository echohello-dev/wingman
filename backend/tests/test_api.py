"""
Basic API tests for Wingman backend
"""
import pytest
from app.database import init_db
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    """Initialize database for all tests"""
    init_db()


def test_root_endpoint():
    """Test the root endpoint"""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Wingman"
    assert "version" in data
    assert data["status"] == "running"


def test_health_endpoint():
    """Test the health check endpoint"""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"


def test_documents_endpoint_list():
    """Test listing documents"""
    response = client.get("/api/documents")
    assert response.status_code == 200
    data = response.json()
    assert "documents" in data
    assert isinstance(data["documents"], list)


def test_documents_endpoint_create():
    """Test creating a document"""
    doc_data = {
        "title": "Test Document",
        "content": "This is test content for indexing.",
        "source": "test"
    }
    response = client.post("/api/documents", json=doc_data)
    assert response.status_code in [200, 201]


class TestDocumentOperations:
    """Tests for document operations"""
    
    def test_create_and_retrieve_document(self):
        """Test creating a document and verifying it can be retrieved"""
        doc_data = {
            "title": "Integration Test Doc",
            "content": "Integration test content with specific keywords.",
            "source": "integration_test"
        }
        
        # Create document
        create_response = client.post("/api/documents", json=doc_data)
        assert create_response.status_code in [200, 201]
        
        # List documents
        list_response = client.get("/api/documents")
        assert list_response.status_code == 200
        data = list_response.json()
        assert len(data["documents"]) > 0
    
    def test_document_with_special_characters(self):
        """Test creating document with special characters"""
        doc_data = {
            "title": "Special Chars: !@#$%^&*()",
            "content": "Content with emojis 🎉 and symbols → ← ↑ ↓",
            "source": "test"
        }
        response = client.post("/api/documents", json=doc_data)
        assert response.status_code in [200, 201]
    
    def test_document_with_markdown(self):
        """Test creating document with markdown content"""
        doc_data = {
            "title": "Markdown Documentation",
            "content": """# Header
## Subheader
- Bullet point 1
- Bullet point 2

Code example:
```python
def hello():
    return "world"
```
""",
            "source": "markdown_test"
        }
        response = client.post("/api/documents", json=doc_data)
        assert response.status_code in [200, 201]

