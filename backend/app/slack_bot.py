"""
Slack Bot ingestion with Pi Durable answer and delivery jobs
"""
import io
import logging
import re
from typing import Any, Dict

import httpx
from app import agent_runtime
from app.config import settings
from app.database import Document, SessionLocal, SlackMessage
from app.rag import rag_engine
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError


logger = logging.getLogger(__name__)
THUMB_REACTIONS = {"thumbsup": "+1", "+1": "+1", "thumbsdown": "-1", "-1": "-1"}
QUESTION_PROMPT = "How can I help you? Please provide a question."


class RepeatedThreadCursorError(Exception):
    """Slack returned a pagination cursor already used for this thread."""


class SlackBot:
    """Wingman Slack Bot with RAG capabilities"""
    
    def __init__(self):
        """Initialize Slack Bot"""
        self.app = App(
            token=settings.SLACK_BOT_TOKEN,
            signing_secret=settings.SLACK_SIGNING_SECRET
        )
        self.client = WebClient(token=settings.SLACK_BOT_TOKEN)
        
        # Register event handlers
        self._register_handlers()
    
    def _register_handlers(self):
        """Register Slack event handlers"""
        
        @self.app.event("app_mention")
        def handle_mention(event, client, context):
            channel = event["channel"]
            thread = event.get("thread_ts") or event["ts"]
            self._store_message(event)

            question = event.get("text", "")
            bot_user_id = context.get("bot_user_id")
            if bot_user_id:
                mention = f"<@{bot_user_id}>"
                question = question.replace(f" {mention} ", " ").replace(mention, "")
            question = question.strip()
            if not question:
                client.chat_postMessage(channel=channel, thread_ts=thread, text=QUESTION_PROMPT)
                return

            team = context.get("team_id", "unknown")
            messages = self._get_thread_messages(channel, thread)
            try:
                rag_engine.index_slack_thread(messages, channel)
            except Exception as exc:
                logger.error(
                    "Slack thread context indexing failed",
                    extra={"channel_id": channel, "thread_ts": thread, "error_type": type(exc).__name__},
                )

            try:
                rag_engine.submit_slack(
                    question, channel,
                    f"{team}:thread:{channel}:{thread}",
                    f"{team}:mention:{channel}:{event['ts']}", thread,
                )
            except Exception:
                logger.exception("Failed to enqueue mention")
                client.chat_postMessage(channel=channel, thread_ts=thread,
                    text="I couldn't queue your question. Please try again.")

        @self.app.event("message")
        def handle_message(event, client, context):
            if event.get("channel_type") != "im" or event.get("bot_id") or event.get("subtype"):
                return
            channel = event["channel"]
            thread = event.get("thread_ts") or event["ts"]
            team = context.get("team_id", "unknown")
            try:
                self._store_message(event)
                rag_engine.submit_slack(
                    event.get("text", ""), channel, f"{team}:dm:{channel}:{event['user']}",
                    f"{team}:dm:{channel}:{event['ts']}", thread,
                )
            except Exception:
                logger.exception("Failed to enqueue DM")
                client.chat_postMessage(channel=channel, thread_ts=thread,
                    text="I couldn't queue your question. Please try again.")

        @self.app.command("/wingman")
        def handle_command(ack, command, client, context):
            ack()
            channel = command["channel_id"]
            question = command.get("text", "").strip()
            if not question:
                client.chat_postMessage(channel=channel, text=QUESTION_PROMPT)
                return
            try:
                team = command["team_id"]
                rag_engine.submit_slack(
                    question, channel, f"{team}:command:{channel}:{command['user_id']}",
                    f"{team}:command:{command['trigger_id']}", command.get("thread_ts"),
                )
            except Exception:
                logger.exception("Failed to enqueue slash command")
                client.chat_postMessage(channel=channel,
                    text="I couldn't queue your question. Please try again.")

        @self.app.event("reaction_added")
        def handle_reaction(event, context):
            item = event.get("item")
            if not isinstance(item, dict) or item.get("type") != "message":
                return
            channel, message_ts, user_id = item.get("channel"), item.get("ts"), event.get("user")
            if not all(isinstance(value, str) and value.strip() for value in (channel, message_ts, user_id)):
                return
            if user_id == context.get("bot_user_id"):
                return
            reaction = event.get("reaction")
            if not isinstance(reaction, str):
                return
            base_reaction = re.sub(r"::skin-tone-[2-6]$", "", reaction)
            thumb = THUMB_REACTIONS.get(base_reaction)
            if thumb is not None:
                try:
                    agent_runtime.record_slack_feedback(channel, message_ts, user_id, thumb)
                except httpx.HTTPError:
                    logger.exception("Failed to record Slack answer feedback")
        
        @self.app.event("file_shared")
        def handle_file_shared(event, say):
            """Handle file uploads to index them automatically"""
            logger.info(f"File shared: {event}")
            
            try:
                file_id = event.get("file_id")
                user_id = event.get("user_id")
                channel_id = event.get("channel_id")
                
                # Get file info
                file_info = self.client.files_info(file=file_id)
                file_data = file_info.get("file", {})
                
                if not file_data:
                    logger.error(f"Could not retrieve file info for {file_id}")
                    return
                
                # Process and index the file
                success = self._process_and_index_file(file_data, channel_id, user_id)
                
                if success:
                    # React to the file to indicate it was indexed
                    if file_data.get("shares"):
                        # Get the message timestamp from shares
                        for channel, shares in file_data.get("shares", {}).get("public", {}).items():
                            if shares:
                                ts = shares[0].get("ts")
                                if ts:
                                    self.client.reactions_add(
                                        channel=channel,
                                        timestamp=ts,
                                        name="white_check_mark"
                                    )
                    
                    logger.info(f"Successfully indexed file: {file_data.get('name')}")
                else:
                    logger.warning(f"Could not index file: {file_data.get('name')}")
                    
            except Exception as e:
                logger.error(f"Error handling file upload: {e}")
    
    def _get_thread_messages(self, channel_id: str, thread_ts: str) -> list:
        """Retrieve available messages across all pages of a Slack thread."""
        messages = []
        cursor = None
        seen_cursors = set()
        try:
            while True:
                result = self.client.conversations_replies(
                    channel=channel_id,
                    ts=thread_ts,
                    cursor=cursor,
                    limit=200,
                )
                messages.extend(result.get("messages", []))
                cursor = (result.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
                if cursor in seen_cursors:
                    raise RepeatedThreadCursorError
                seen_cursors.add(cursor)
        except Exception as exc:
            fields = {
                "channel_id": channel_id,
                "thread_ts": thread_ts,
                "messages_fetched": len(messages),
                "error_type": type(exc).__name__,
            }
            if isinstance(exc, SlackApiError):
                response = exc.response
                fields["slack_http_status"] = response.status_code
                if isinstance(response.data, dict):
                    slack_error = response.data.get("error")
                    if isinstance(slack_error, str):
                        fields["slack_error"] = slack_error
            logger.error("Slack thread context retrieval stopped", extra=fields)
        return messages
    
    def _store_message(self, event: Dict[str, Any]):
        """Store message in database"""
        try:
            with SessionLocal() as db:
                message = SlackMessage(
                    message_ts=event.get("ts"),
                    channel_id=event.get("channel"),
                    user_id=event.get("user"),
                    text=event.get("text"),
                    thread_ts=event.get("thread_ts"),
                    msg_metadata=event
                )
                db.add(message)
                db.commit()
        except Exception as e:
            logger.error(f"Error storing message: {e}")
    
    def _process_and_index_file(self, file_data: Dict[str, Any], channel_id: str, user_id: str) -> bool:
        """
        Download, process, and index a file from Slack
        
        Args:
            file_data: File metadata from Slack API
            channel_id: Channel where file was shared
            user_id: User who shared the file
            
        Returns:
            True if successful, False otherwise
        """
        try:
            file_url = file_data.get("url_private")
            file_name = file_data.get("name", "unknown")
            file_type = file_data.get("filetype", "").lower()
            file_mimetype = file_data.get("mimetype", "")
            
            if not file_url:
                logger.error("File URL not available")
                return False
            
            # Download file content
            headers = {"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"}
            with httpx.Client() as client:
                response = client.get(file_url, headers=headers)
            
            if response.status_code != 200:
                logger.error(f"Failed to download file: HTTP {response.status_code}")
                return False
            
            # Extract text content based on file type
            content = self._extract_file_content(response.content, file_type, file_mimetype)
            
            if not content:
                logger.warning(f"Could not extract content from {file_name}")
                return False
            
            # Store in database
            with SessionLocal() as db:
                document = Document(
                    title=file_name,
                    content=content,
                    source="slack_upload",
                    doc_metadata={
                        "channel_id": channel_id,
                        "user_id": user_id,
                        "file_id": file_data.get("id"),
                        "file_type": file_type,
                        "uploaded_at": file_data.get("created")
                    }
                )
                db.add(document)
                db.commit()
            
            # Index in vector store
            rag_engine.index_document(
                title=file_name,
                content=content,
                source=f"slack_upload:{channel_id}"
            )
            
            logger.info(f"Successfully processed and indexed file: {file_name}")
            return True
            
        except Exception as e:
            logger.error(f"Error processing file: {e}")
            return False
    
    def _extract_file_content(self, file_bytes: bytes, file_type: str, mimetype: str) -> str:
        """
        Extract text content from various file types
        
        Args:
            file_bytes: Raw file content
            file_type: File extension
            mimetype: MIME type
            
        Returns:
            Extracted text content or empty string
        """
        try:
            # Plain text files
            if file_type in ["txt", "md", "markdown", "log", "csv", "json", "xml", "yaml", "yml"]:
                return file_bytes.decode("utf-8", errors="ignore")
            
            # Python files
            if file_type in ["py", "js", "ts", "java", "cpp", "c", "h", "go", "rb", "php", "sh"]:
                return file_bytes.decode("utf-8", errors="ignore")
            
            # PDF files
            if file_type == "pdf" or mimetype == "application/pdf":
                try:
                    from pypdf import PdfReader
                    pdf_file = io.BytesIO(file_bytes)
                    reader = PdfReader(pdf_file)
                    text = ""
                    for page in reader.pages:
                        text += page.extract_text() + "\n"
                    return text
                except ImportError:
                    logger.warning("pypdf not available, cannot process PDF files")
                    return ""
            
            # Word documents
            if file_type in ["docx", "doc"] or mimetype in ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"]:
                try:
                    from docx import Document as DocxDocument
                    docx_file = io.BytesIO(file_bytes)
                    doc = DocxDocument(docx_file)
                    text = "\n".join([paragraph.text for paragraph in doc.paragraphs])
                    return text
                except ImportError:
                    logger.warning("python-docx not available, cannot process Word documents")
                    return ""
            
            # HTML files
            if file_type in ["html", "htm"] or "text/html" in mimetype:
                # Simple HTML stripping (basic implementation)
                content = file_bytes.decode("utf-8", errors="ignore")
                # Remove script and style tags
                content = re.sub(r'<script[^>]*>.*?</script>', '', content, flags=re.DOTALL | re.IGNORECASE)
                content = re.sub(r'<style[^>]*>.*?</style>', '', content, flags=re.DOTALL | re.IGNORECASE)
                # Remove all HTML tags
                content = re.sub(r'<[^>]+>', '', content)
                # Clean up whitespace
                content = re.sub(r'\s+', ' ', content).strip()
                return content
            
            logger.warning(f"Unsupported file type: {file_type} ({mimetype})")
            return ""
            
        except Exception as e:
            logger.error(f"Error extracting file content: {e}")
            return ""
    
    def start(self):
        """Start the bot"""
        if settings.SLACK_APP_TOKEN:
            # Use Socket Mode for local development
            logger.info("Starting bot in Socket Mode...")
            handler = SocketModeHandler(self.app, settings.SLACK_APP_TOKEN)
            handler.start()
        else:
            logger.info("Socket Mode not enabled. Use Socket Mode for local development.")
            logger.info("For production, use a web server to handle events.")


# Global bot instance
slack_bot = SlackBot()
