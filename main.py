import os
import asyncio
import feedparser
import requests
from bs4 import BeautifulSoup
from telegram import Bot, InputMediaPhoto
from telegram.error import TelegramError
import aiohttp
from openai import OpenAI
import time
import re
import html
import logging

# ==================== КОНФИГУРАЦИЯ ====================
DEEPSEEK_API_KEY = "sk-Dw15pWSTtWDeuSmGHYuSPA"
TELEGRAM_BOT_TOKEN = "7327877059:AAGHbfQzKM1j2ZdjwKb0Q20Zq19uGKUnkZg"
TELEGRAM_CHANNEL = "@KeyRushChannel"
RSS_FEED_URL = "https://www.goha.ru/rss/industry"
CHECK_INTERVAL = 1800  # 30 минут
# ======================================================

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('rss_parser.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

print("🎮 KeyRush News Parser запущен!")
print("📊 Настройки конфигурации:")
print(f"   • DeepSeek API: {'✅' if DEEPSEEK_API_KEY else '❌'}")
print(f"   • Telegram Bot: {'✅' if TELEGRAM_BOT_TOKEN else '❌'}")
print(f"   • Канал: {TELEGRAM_CHANNEL}")
print(f"   • RSS лента: {RSS_FEED_URL}")
print("=" * 50)

# Инициализация клиентов с шлюзовой ссылкой
deepseek_client = OpenAI(
    api_key=DEEPSEEK_API_KEY, 
    base_url="https://hubai.loe.gg/v1"
)
telegram_bot = Bot(token=TELEGRAM_BOT_TOKEN)

# Хранилище обработанных новостей
processed_entries = set()

async def fetch_news():
    """Получение новостей из RSS-ленты"""
    try:
        logger.info("📡 Получаем новости из RSS...")
        feed = feedparser.parse(RSS_FEED_URL)
        logger.info(f"✅ Найдено {len(feed.entries)} новостей")
        return feed.entries
    except Exception as e:
        logger.error(f"❌ Ошибка при получении RSS: {e}")
        return []

def extract_content_from_rss(entry):
    """Извлечение контента из RSS записи"""
    try:
        content = ""
        
        if hasattr(entry, 'content') and entry.content:
            content = entry.content[0].value
        elif hasattr(entry, 'description') and entry.description:
            content = entry.description
        elif hasattr(entry, 'summary') and entry.summary:
            content = entry.summary
        
        if content:
            soup = BeautifulSoup(content, 'html.parser')
            clean_text = soup.get_text().strip()
            clean_text = re.sub(r'\s+', ' ', clean_text)
            clean_text = html.unescape(clean_text)
            return clean_text[:2000], []
        
        return "", []
        
    except Exception as e:
        logger.error(f"❌ Ошибка при обработке RSS контента: {e}")
        return "", []

async def get_article_image(entry_link):
    """Пытаемся получить главное изображение статьи"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.get(entry_link, headers=headers, timeout=10) as response:
                if response.status == 200:
                    html_content = await response.text()
                    soup = BeautifulSoup(html_content, 'html.parser')
                    
                    og_image = soup.find('meta', property='og:image')
                    if og_image and og_image.get('content'):
                        image_url = og_image['content']
                        if image_url.startswith('//'):
                            image_url = 'https:' + image_url
                        elif image_url.startswith('/'):
                            image_url = 'https://www.goha.ru' + image_url
                        return [image_url]
                    
                    for img in soup.find_all('img', src=True):
                        src = img['src']
                        if src and ('upload' in src or 'media' in src):
                            if src.startswith('//'):
                                src = 'https:' + src
                            elif src.startswith('/'):
                                src = 'https://www.goha.ru' + src
                            return [src]
        
        return []
    except Exception as e:
        logger.error(f"❌ Ошибка при получении изображения: {e}")
        return []

async def rewrite_with_ai(title, content):
    """Переписывание текста через нейросеть в нужном формате"""
    try:
        if not content.strip():
            return create_default_post(title)
        
        logger.info("🤖 Нейросеть обрабатывает контент...")
        
        system_prompt = """Ты пишешь информационные посты для Telegram-канала об играх @KeyRushChannel.

ФОРМАТИРОВАНИЕ:
Используй HTML-теги Telegram для структурирования информации:
• <b>жирный текст</b> - для заголовков и ключевых фактов
• <i>курсив</i> - для названий игр, студий, терминов
• <u>подчеркнутый текст</u> - для выделения важной информации
• <s>зачеркнутый текст</s> - для указания изменений или устаревших данных
• <code>моноширинный текст</code> - для версий игр, системных требований, цифр
• <tg-spoiler>текст</tg-spoiler> - для скрытия деталей сюжета или спойлеров
• <a href="URL">текст</a> - для ссылок
• Комбинирование тегов разрешено: <b><i>текст</i></b>
• Разделяй абзацы переносами строк

СТИЛЬ И СОДЕРЖАНИЕ:
• Излагай информацию нейтрально, без личных оценок
• Предоставляй факты и детали из новости
• Избегай эмоциональных выражений, восклицательных знаков
• Не добавляй призывы к обсуждению
• Не используй шаблонные фразы
• Не упоминай источник информации
• Длина: 3-4 абзаца по 1-3 предложения

СТРУКТУРА:
1. Основная информация о новости
2. Детали и особенности
3. Контекст или дополнительные сведения
4. Завершение с ссылкой на канал

ЭМОДЗИ:
• В основном тексте не используй эмодзи
• В конце можно добавить 1 эмодзи, если он уместен
• Эмодзи должен быть частью предложения

ССЫЛКА НА КАНАЛ:
Обязательно добавь: <a href="https://t.me/KeyRushChannel">Подписаться на канал</a>

ПРИМЕР:
<b>Обновление Cyberpunk 2077</b>

Вышло обновление <i>Cyberpunk 2077</i> версии <code>2.1</code>. Добавлена система метро и новые побочные задания.

Исправлены <u>основные технические проблемы</u> предыдущих версий. <s>Старая система передвижения</s> заменена на улучшенную.

Работа над проектом продолжается, следующее крупное обновление планируется на <code>2024 год</code>.

<a href="https://t.me/KeyRushChannel">Подписаться на канал</a>"""

        user_content = f"""Новость: {title}

Исходный текст:
{content}

Создай информационный пост на основе этих данных. Сохрани нейтральный тон, предоставь факты. Используй HTML-теги для структурирования информации.

Не добавляй эмоциональную оценку, не призывай к обсуждению, не упоминай источник."""

        response = deepseek_client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            max_tokens=1000,
            temperature=0.8,
            presence_penalty=0.6,
            frequency_penalty=0.5
        )
        
        result = response.choices[0].message.content.strip()
        
        # Убедимся, что есть правильная ссылка на канал
        if 'href="https://t.me/KeyRushChannel"' not in result:
            result += f'\n\n<a href="https://t.me/KeyRushChannel">Подписаться на канал</a>'
        
        logger.info("✅ Нейросеть обработала контент")
        return result
        
    except Exception as e:
        logger.error(f"❌ Ошибка нейросети: {e}")
        return create_fallback_post(title)

def create_default_post(title):
    """Создание поста по умолчанию"""
    return f"""<b>{title}</b>

Интересная новость из мира игр. Подробности уже скоро появятся в нашем канале. 👀

<code>Следите за обновлениями</code>

<a href="https://t.me/KeyRushChannel">Подписаться на канал</a>"""

def create_fallback_post(title):
    """Создание поста вручную при ошибке"""
    return f"""<b>{title}</b>

Любопытная информация для фанатов игр. <i>Следите за обновлениями</i> в нашем канале! 🔥

<u>Будьте первыми</u> кто узнает новости!

<a href="https://t.me/KeyRushChannel">Подписаться на канал</a>"""

async def download_image(image_url):
    """Скачивание изображения"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.get(image_url, headers=headers, timeout=10) as response:
                if response.status == 200:
                    return await response.read()
        return None
    except Exception as e:
        logger.error(f"❌ Ошибка при скачивании изображения: {e}")
        return None

def clean_telegram_html(text):
    """Очистка и валидация HTML для Telegram"""
    # Разрешенные теги в Telegram
    allowed_tags = {
        'b', 'strong', 'i', 'em', 'u', 'ins', 's', 'strike', 'del',
        'code', 'pre', 'a', 'tg-spoiler'
    }
    
    # Убираем все неразрешенные теги
    pattern = r'<(?!\/?(?:{})\b)[^>]+>'.format('|'.join(allowed_tags))
    text = re.sub(pattern, '', text)
    
    # Заменяем синонимичные теги на стандартные
    replacements = [
        (r'<strong>(.*?)</strong>', r'<b>\1</b>'),
        (r'<em>(.*?)</em>', r'<i>\1</i>'),
        (r'<ins>(.*?)</ins>', r'<u>\1</u>'),
        (r'<strike>(.*?)</strike>', r'<s>\1</s>'),
        (r'<del>(.*?)</del>', r'<s>\1</s>'),
    ]
    
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    
    # Убираем лишние пробелы после очистки тегов
    text = re.sub(r'\n\s*\n', '\n\n', text)
    text = text.strip()
    
    return text

async def send_to_telegram(post_text, images):
    """Отправка поста в Telegram-канал"""
    try:
        logger.info("📤 Отправляем пост в Telegram...")
        
        # Очищаем и валидируем HTML
        cleaned_text = clean_telegram_html(post_text)
        
        # Проверяем корректность HTML
        open_tags = re.findall(r'<(\w+)', cleaned_text)
        close_tags = re.findall(r'</(\w+)', cleaned_text)
        
        if len(open_tags) != len(close_tags):
            logger.warning("⚠️ Возможна проблема с балансом тегов")
        
        if images:
            for img_url in images:
                img_data = await download_image(img_url)
                if img_data:
                    await telegram_bot.send_photo(
                        chat_id=TELEGRAM_CHANNEL,
                        photo=img_data,
                        caption=cleaned_text,
                        parse_mode='HTML'
                    )
                    logger.info("✅ Пост с изображением отправлен!")
                    return True
        
        await telegram_bot.send_message(
            chat_id=TELEGRAM_CHANNEL,
            text=cleaned_text,
            parse_mode='HTML',
            disable_web_page_preview=False
        )
        logger.info("✅ Текстовый пост отправлен!")
        return True
        
    except Exception as e:
        logger.error(f"❌ Ошибка при отправке: {e}")
        
        try:
            # Пробуем отправить без HTML форматирования
            plain_text = re.sub(r'<[^>]+>', '', post_text)
            
            # Добавляем ссылку вручную
            plain_text += '\n\nПодписаться: t.me/KeyRushChannel'
            
            await telegram_bot.send_message(
                chat_id=TELEGRAM_CHANNEL,
                text=plain_text
            )
            logger.info("✅ Пост отправлен без форматирования")
            return True
        except Exception as e2:
            logger.error(f"❌ Критическая ошибка отправки: {e2}")
            return False

async def process_news():
    """Основная функция обработки новостей"""
    logger.info("\n" + "=" * 50)
    logger.info(f"🕐 Проверяем новые новости... {time.strftime('%H:%M:%S')}")
    
    entries = await fetch_news()
    if not entries:
        logger.info("ℹ️ Новых новостей не найдено")
        return 0
    
    for entry in entries:
        entry_id = entry.get('id', entry.link)
        
        if entry_id not in processed_entries:
            logger.info(f"\n📰 Обрабатываем: {entry.title}")
            
            import random
            wait_time = random.randint(10, 30)
            logger.info(f"⏳ Ждем {wait_time} секунд...")
            await asyncio.sleep(wait_time)
            
            original_text, _ = extract_content_from_rss(entry)
            images = await get_article_image(entry.link)
            post_text = await rewrite_with_ai(entry.title, original_text)
            
            success = await send_to_telegram(post_text, images)
            
            if success:
                processed_entries.add(entry_id)
                logger.info(f"✅ Новость отправлена!")
                return 1
            
            logger.error("❌ Ошибка отправки")
            return 0
    
    logger.info("ℹ️ Нет новых новостей для обработки")
    return 0

async def main():
    """Основная функция"""
    print("\n🎯 KeyRush News Parser запущен!")
    print("💡 Будет обрабатывать по 1 новости каждые 30 минут")
    print("📝 Поддержка ВСЕХ тегов форматирования: жирный, курсив, подчеркивание, зачеркивание, моноширинный, спойлеры")
    print("⏸️ Для остановки: Ctrl+C")
    
    try:
        me = await telegram_bot.get_me()
        print(f"🤖 Бот: {me.first_name} (@{me.username})")
    except Exception as e:
        print(f"❌ Ошибка Telegram: {e}")
        return
    
    while True:
        try:
            await process_news()
            print(f"\n⏳ Следующая проверка через {CHECK_INTERVAL//60} минут...")
            await asyncio.sleep(CHECK_INTERVAL)
        except KeyboardInterrupt:
            print("\n🛑 Остановлено пользователем")
            break
        except Exception as e:
            print(f"❌ Ошибка: {e}")
            await asyncio.sleep(300)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 До свидания!")