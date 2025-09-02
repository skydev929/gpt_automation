import json
import logging
import asyncio
from fastapi import HTTPException
from openai import AsyncOpenAI
from backend.models.chat import Chat
from backend.config import settings

from backend.models.communicate import Communicate
from backend.services.weaviate_service import (
    get_weaviate_client,
    save_message_to_weaviate,
    get_recent_messages,
    get_recent_communicates,
    search_relevant_messages,
    search_communicate,
    save_communicate_to_weaviate,
)

from backend.services.gmail_send_service import send_gmail_message

wclient = None
client = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def build_prompt(history, current_message):
    recent_msgs = [msg for msg in history if msg.get("source") == "recent"]
    relevant_msgs = [msg for msg in history if msg.get("source") == "relevant"]

    def format_history(msgs):
        formatted = []
        for msg in msgs:
            other = msg.get("text", "")
            mine = msg.get("my_message", "")
            timestamp = msg.get("timestamp", "")
            formatted.append(f"{{{other}, {mine}, {timestamp}}}")
        return "\n".join(formatted)

    def format_history1(msgs):
        formatted = []
        for msg in msgs:
            other = msg.get("text", "")
            timestamp = msg.get("timestamp", "")
            formatted.append(f"{{{other}, {timestamp}}}")
        return "\n".join(formatted)

    recent_history_str = format_history(recent_msgs)
    relevant_history_str = format_history(relevant_msgs)

    system_instruction = (
        "I am an entrepreneur.\n"
        "Below is a conversation between me and another person.\n"
        "Each exchange is written in the format: {the other person's message, my message, timestamp}.\n"
        f"{recent_history_str}\n"
        "And this is chat histories you have to refer.\n"
        "Each history is written in the format: {history, timestamp}.\n"
        f"{relevant_history_str}\n"
        "Role: Think as me (a real human, not an assistant)"
        "Analyze: Tone, intent, emotion of the latest message"
        "Use: Only relevant past context"
        "Consider: Relationship type (casual/professional), emotional flow (trust, humor, tension)"
        "Goal: Respond naturally to move the conversation forward"
        "Style: Output only my next message"
        "Use human, realistic tone (casual, warm, witty, or empathetic)"
        "Avoid robotic or scripted language"
        "Reminder: This is real conversation, not chatbot interaction"
        "Message Type: May be a question or statement — respond accordingly"
    )
    prompt = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": current_message},
    ]
    return prompt

def build_communicate_prompt(history, current_message):
    logger.info(f"Building communicate prompt with history: {history} and current message: {current_message}")
    recent_msgs = [msg for msg in history if msg.get("source") == "recent"]
    relevant_msgs = [msg for msg in history if msg.get("source") == "relevant"]

    # def format_history(msgs):
    #     formatted = []
    #     for msg in msgs:
    #         message = msg.get("text", "")
    #         send = msg.get("send", "")
    #         timestamp = msg.get("timestamp", "")
    #         formatted.append(f"{{{send}, {sender}, {timestamp}}}")
    #     return "\n".join(formatted)

    # recent_history_str = format_history(recent_msgs)
    # relevent_history_str = format_history(relevent_msgs)

    system_instruction = (
        "I am an entrepreneur.\n"
        "Below is a conversation between me and another person.\n"
        "Each exchange is written in the format: {message,whose message, timestamp}.\n"
        # f"{recent_history_str}\n"
        "Role: Think as me (a real human, not an assistant)"
        "Analyze: Tone, intent, emotion of the latest message"
        "Use: Only relevant past context"
        "Consider: Relationship type (casual/professional), emotional flow (trust, humor, tension)"
        "Goal: Respond naturally to move the conversation forward"
        "Style: Output only my next message"
        "Use human, realistic tone (casual, warm, witty, or empathetic)"
        "Avoid robotic or scripted language"
        "Reminder: This is real conversation, not chatbot interaction"
        "Message Type: May be a question or statement — respond accordingly"
    )
    prompt = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": current_message},
    ]
    return prompt

async def process_chat_message(db, user, message: str):
    global client
    if client is None:
        try:
            client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        except Exception as e:
            logger.error(f"Failed to create OpenAI client: {e}")
            raise HTTPException(status_code=500, detail=f"OpenAI client error: {e}")

    global wclient
    if wclient is None:
        try:
            wclient = get_weaviate_client()
        except RuntimeError as e:
            logger.error(f"Weaviate client error: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    recent_objs = await get_recent_messages(db, user.id, N=6)
    recent_messages = [
        {"text": obj.message, "my_message": obj.response, "timestamp": str(obj.created_at), "source": "recent"}
        for obj in recent_objs
    ]

    # Use text search for relevant messages
    relevant_objs = await search_relevant_messages(wclient, message, top_k=10)
    logger.info(f"relevant_objs: {relevant_objs}")
    recent_texts = set(msg["text"] for msg in relevant_objs)
    relevant_messages = [
        {"text": obj["text"], "timestamp": obj["timestamp"], "source": "relevant"}
        for obj in relevant_objs if obj["text"] not in recent_texts
    ]
    logger.info(f"relevant message: {relevant_messages}")


    prompt_history = (
        sorted(recent_messages, key=lambda x: x["timestamp"], reverse=True)
        +
        sorted(relevant_messages, key=lambda x: x["timestamp"], reverse=True)
    )

    prompt_messages = build_prompt(prompt_history, message)
    logger.info(f"Prompt: {prompt_messages}")

    try:
        response = await client.chat.completions.create(
            model="gpt-4o",
            messages=prompt_messages,
            temperature=0.9,
            timeout=10
        )
        response_text = response.choices[0].message.content
    except Exception as e:
        logger.error(f"OpenAI API error: {e}")
        raise HTTPException(status_code=500, detail=f"OpenAI error: {e}")

    try:
        chat = Chat(
            user_id=user.id,
            message=message,
            response=response_text,
            media_ids=json.dumps([])
        )
        db.add(chat)
        await db.commit()
        await db.refresh(chat)
    except Exception as e:
        logger.error(f"Database error: {e}")
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    # Save response to Weaviate (no embedding needed)
    await save_message_to_weaviate(wclient, user.id, f"Other:{message}, me:{response_text}")

    return {
        "type": "text",
        "text": response_text,
        "media": None
    }


async def reply_messages(db, data):
    global client
    if client is None:
        try:
            client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        except Exception as e:
            logger.error(f"Failed to create OpenAI client: {e}")
            raise HTTPException(status_code=500, detail=f"OpenAI client error: {e}")

    global wclient
    if wclient is None:
        try:
            wclient = get_weaviate_client()
        except RuntimeError as e:
            logger.error(f"Weaviate client error: {e}")
            raise HTTPException(status_code=500, detail=str(e))
    logger.info(f"Start embedding {data}")
    logger.info(f"data['history'] {data['history']}")
    # Save all messages to Weaviate
    for history in data['history']:
        logger.info(f"Processing history for user: {history}")
        # for item in history.message:
        #     print(f"Processing message:{item}")
            # if item.send == "me": 
            #     await save_communicate_to_weaviate(item.text, data.account_email, history.user, item.time)
            # else:
            #     await save_communicate_to_weaviate(item.text, history.user, data.account_email, item.time)

    # Generate agent replies for each conversation
    logger.info(f"Main operation started")
    for history in data['history']:
        # Get recent messages from DB
        
        if history['message'][0]['send'] == "me":
            continue
        recent_objs = await get_recent_communicates(db, data['account_email'], history['user'], 10)
        logger.info(f"recent_objs from DB: {recent_objs}")
        recent_messages = [
            {
                "text": obj.message,
                "send": "me" if obj.sender == data['account_email'] else "other",
                "timestamp": str(obj.created_at),
                "source": "recent"
            }
            for obj in recent_objs
        ]
        
        logger.info(f"converted recent messages: {recent_messages}")

        # Get relevant messages from Weaviate
        relevant_objs = await search_communicate(wclient, data['account_email'], history['user'],history['message'][0]["text"], top_k=10)
        
        logger.info(f"relevant_objs from Weaviate: {relevant_objs}")
        recent_texts = set(msg["text"] for msg in recent_messages)
        relevant_messages = [
            {
                "text": obj.properties["text"],
                "send": "me" if obj.properties.get("sender") == data['account_email'] else "other",
                "timestamp": obj.properties.get("timestamp", ""),
                "source": "relevant"
            }
            for obj in relevant_objs if obj.properties["text"] not in recent_texts
        ]
        
        logger.info(f"relevant messages: {relevant_messages}")
        prompt_history = (
            sorted(recent_messages, key=lambda x: x["timestamp"], reverse=True)
            +
            sorted(relevant_messages, key=lambda x: x["timestamp"], reverse=True)
        )
        logger.info(f"prompt history: {prompt_history}")

        # Use last message in conversation as prompt
        last_message = history['message'][0]['text'] if history['message'] else ""
        prompt_messages = build_communicate_prompt(prompt_history, last_message)
        logger.info(f"prompt_messages: {prompt_messages}")
        try:
            # response = await client.chat.completions.create(
            #     model="gpt-4o",
            #     messages=prompt_messages,
            #     temperature=0.9,
            #     timeout=10
            # )
            # response_text = response.choices[0].message.content
            status = await send_gmail_message(data['account_email'], history["user"], "response_text", history['message'][0]['thread_id'],db)
            # logger.info(f"Response: {response_text}")
        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            raise HTTPException(status_code=500, detail=f"OpenAI error: {e}")
    return data


#  {'account_email': 'skylinedream8@gmail.com', 
#  'history': [{'user': 'skyelitedream8@gmail.com', 
#  'message': [{'text': 'Do you know about programming?', 
#  'send': 'me', 
#  'time': datetime.datetime(2025, 8, 9, 1, 6, 55, tzinfo=datetime.timezone(datetime.timedelta(seconds=28800)))}]}],
#   'synced': 1, 'skipped': 4, 'error': None}