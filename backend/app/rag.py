"""
RAG (Retrieval Augmented Generation) implementation
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.config import settings
from app.database import ConversationHistory, SessionLocal
from app.vector_store import vector_store
from app import agent_runtime
from app import rules

logger = logging.getLogger(__name__)


class RAGEngine:
    """RAG engine for answering questions based on retrieved context"""
    
    def get_conversation_history(self, conversation_id: str) -> str:
        """
        Retrieve recent conversation history
        
        Args:
            conversation_id: Unique identifier for the conversation
            
        Returns:
            Formatted conversation history string
        """
        try:
            db = SessionLocal()
            
            # Calculate timeout threshold
            timeout_threshold = datetime.utcnow() - timedelta(minutes=settings.CONVERSATION_TIMEOUT_MINUTES)
            
            # Retrieve recent messages in chronological order
            history = db.query(ConversationHistory).filter(
                ConversationHistory.conversation_id == conversation_id,
                ConversationHistory.created_at >= timeout_threshold
            ).order_by(
                ConversationHistory.created_at.asc()
            ).limit(settings.CONVERSATION_MEMORY_WINDOW).all()
            
            db.close()
            
            if not history:
                return ""
            
            # Format history
            formatted_history = "Previous conversation:\n"
            for entry in history:
                role_label = "User" if entry.role == "user" else "Assistant"
                formatted_history += f"{role_label}: {entry.message}\n"
            
            formatted_history += "\n"
            return formatted_history
            
        except Exception as e:
            logger.error(f"Error retrieving conversation history: {e}")
            return ""
    
    def _store_conversation_turn(self, conversation_id: str, user_id: str, channel_id: str, 
                                  role: str, message: str, message_ts: Optional[str] = None):
        """
        Store a conversation turn in the database
        
        Args:
            conversation_id: Unique identifier for the conversation
            user_id: Slack user ID
            channel_id: Slack channel ID
            role: "user" or "assistant"
            message: The message content
            message_ts: Optional Slack timestamp
        """
        try:
            db = SessionLocal()
            
            entry = ConversationHistory(
                conversation_id=conversation_id,
                user_id=user_id,
                channel_id=channel_id,
                role=role,
                message=message,
                message_ts=message_ts
            )
            
            db.add(entry)
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"Error storing conversation turn: {e}")
    
    def _retrieved(self, question: str, channel_id=None):
        """Return the retrieved context text and source metadata for a question."""
        search_options = {"channel_id": channel_id} if channel_id else {}
        results = vector_store.similarity_search(question, **search_options)
        if channel_id:
            results = [r for r in results if r.get("metadata", {}).get("channel_id") == channel_id]
        context = "\n\n".join(
            f"From {r['metadata'].get('source', 'unknown')}:\n{r['content']}"
            for r in results
        )
        return context, [r["metadata"] for r in results]

    def _agent_payload(self, question: str, channel_id=None, conversation_id=None,
                       request_id=None, slack=None):
        context, sources = self._retrieved(question, channel_id)
        identifier = request_id or agent_runtime.request_id()
        payload = {
            "request_id": identifier,
            "conversation_id": conversation_id or f"request:{identifier}",
            "question": question,
            "context": context,
            "sources": sources,
        }
        if slack:
            payload["slack"] = slack
        return payload

    def _rule_payload(self, question: str, matched, channel_id=None,
                      conversation_id=None, request_id=None, slack=None):
        """Build a payload that combines a rule's answer with retrieved context.

        The pinned answer travels as approved guidance and the runtime
        summarises it with the retrieved source data instead of returning
        the pinned text on its own.
        """
        context, sources = self._retrieved(question, channel_id)
        identifier = request_id or agent_runtime.request_id()
        payload = {
            "request_id": identifier,
            "conversation_id": conversation_id or f"request:{identifier}",
            "question": question,
            "context": context,
            "sources": [{"source": "operator_rule", "rule_id": matched.rule.id}, *sources],
            "operator_answer": matched.rule.response,
            "operator_summarise": True,
        }
        if slack:
            payload["slack"] = slack
        return payload

    def match_operator_rule(self, question: str):
        """Return the operator rule that fires for a question, if any."""
        return rules.rule_engine.match(question)

    def generate_response(self, question: str, channel_id: str = None,
                         conversation_id: Optional[str] = None,
                         user_id: Optional[str] = None,
                         message_ts: Optional[str] = None,
                         request_id: Optional[str] = None) -> Dict[str, Any]:
        """Retrieve context, then wait for a persisted Pi Durable answer.

        Operator rules run first, so a pinned answer returns without
        retrieval or a Pi job. A rule that asks for context keeps its
        approved wording but retrieves chunks and summarises them with it.
        Legacy PostgreSQL history remains available for audit; Pi owns new
        turns. API callers should supply a request ID to retry an
        interrupted wait safely.
        """
        matched = self.match_operator_rule(question)
        if matched is not None:
            if matched.rule.include_context:
                logger.info(
                    "Operator rule %s answered a question with retrieved context",
                    matched.rule.id,
                )
                return agent_runtime.generate(self._rule_payload(
                    question, matched, channel_id, conversation_id,
                    request_id or (f"slack:{channel_id}:{message_ts}" if message_ts else None),
                ))
            logger.info("Operator rule %s answered a question", matched.rule.id)
            return {
                "answer": matched.rule.response,
                "sources": [{"source": "operator_rule", "rule_id": matched.rule.id}],
                "confidence": "high",
            }
        return agent_runtime.generate(self._agent_payload(
            question, channel_id, conversation_id,
            request_id or (f"slack:{channel_id}:{message_ts}" if message_ts else None),
        ))

    def submit_slack(self, question, channel_id, conversation_id, request_id, thread_ts):
        """Durably enqueue generation and delivery before returning to Slack Bolt.

        Operator rules run first, as in generate_response. A pinned answer
        skips retrieval and model generation, but still goes through the
        Pi job outbox so Slack delivery stays durable and idempotent. A
        rule that asks for context retrieves chunks and summarises them
        with the approved answer.
        """
        matched = self.match_operator_rule(question)
        if matched is not None:
            if matched.rule.include_context:
                logger.info(
                    "Operator rule %s answered a Slack question with retrieved context",
                    matched.rule.id,
                )
                return agent_runtime.submit(self._rule_payload(
                    question, matched, channel_id, conversation_id, request_id,
                    slack={"channel": channel_id, "thread_ts": thread_ts},
                ))
            logger.info("Operator rule %s answered a Slack question", matched.rule.id)
            identifier = request_id or agent_runtime.request_id()
            return agent_runtime.submit({
                "request_id": identifier,
                "conversation_id": conversation_id or f"request:{identifier}",
                "question": question,
                "context": "",
                "sources": [{"source": "operator_rule", "rule_id": matched.rule.id}],
                "operator_answer": matched.rule.response,
                "slack": {"channel": channel_id, "thread_ts": thread_ts},
            })
        return agent_runtime.submit(self._agent_payload(
            question, channel_id, conversation_id, request_id,
            slack={"channel": channel_id, "thread_ts": thread_ts},
        ))

    def index_slack_thread(self, messages: List[Dict[str, Any]], channel_id: str):
        """
        Upsert Slack messages by channel and timestamp for retry-safe retrieval.
        
        Args:
            messages: List of message dictionaries
            channel_id: Channel ID where the thread exists
        """
        chunks = {}
        for msg in messages:
            text = msg.get("text")
            message_ts = msg.get("ts")
            if not isinstance(text, str) or not text.strip():
                continue
            if not isinstance(message_ts, str) or not message_ts.strip():
                logger.warning("Skipping Slack chunk without a message timestamp")
                continue
            metadata = {
                "source": "slack",
                "channel_id": channel_id,
                "message_ts": message_ts,
                "user_id": msg.get("user"),
                "thread_ts": msg.get("thread_ts")
            }
            # Root messages and some Slack events omit user/thread fields.
            # Chroma metadata cannot contain None. Last occurrence wins if
            # the same message appears more than once in this batch.
            chunks[f"slack:{channel_id}:{message_ts}"] = (
                text, {key: value for key, value in metadata.items() if value is not None},
            )

        if chunks:
            vector_store.add_documents(
                [text for text, _ in chunks.values()],
                [metadata for _, metadata in chunks.values()],
                ids=list(chunks),
            )
    
    def index_document(self, title: str, content: str, source: str = "docs", *,
                       document_id: int | None = None):
        """
        Index a document for retrieval
        
        Args:
            title: Document title
            content: Document content
            source: Source of the document
            document_id: Saved record ID for retry-safe replacement of its chunks
        """
        # Split content into chunks if needed
        chunks = self._split_text(content)
        
        metadatas = [
            {
                "source": source,
                "title": title,
                "chunk": i
            }
            for i in range(len(chunks))
        ]
        
        if document_id is None:
            vector_store.add_documents(chunks, metadatas)
        else:
            vector_store.replace_document(document_id, chunks, metadatas)
    
    def _split_text(self, text: str) -> List[str]:
        """Split into overlapping character windows, stopping at the final chunk."""
        chunk_size = settings.CHUNK_SIZE
        overlap = settings.CHUNK_OVERLAP
        
        chunks = []
        start = 0
        
        while start < len(text):
            end = start + chunk_size
            chunk = text[start:end]
            chunks.append(chunk)
            if end >= len(text):
                break
            start = end - overlap
        
        return chunks


# Global instance
rag_engine = RAGEngine()
