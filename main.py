import discord
import asyncio
import aiohttp
import os
from discord.ext import commands, tasks
from dotenv import load_dotenv
import time
from datetime import datetime, timedelta
from typing import Dict, Set, Optional

load_dotenv(override=True)

# Конфигурация
DISCORD_TOKEN = os.getenv('DISCORD_TOKEN')
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID')
VOICE_CHANNELS = [
    1278630411626348565,  # ID первого канала
    1278630351828287529,  # ID второго канала
    330030486758096897   # ID третьего канала
]





# Время кулдауна в секундах (15 минут = 900 секунд)
COOLDOWN_SECONDS = 15 * 60


class UserNotificationCache:
    """Класс для управления кэшем уведомлений пользователей"""

    def __init__(self):
        # Словарь: user_id -> timestamp последнего уведомления
        self._cache: Dict[int, float] = {}

    def is_user_on_cooldown(self, user_id: int) -> bool:
        """Проверяет, находится ли пользователь на кулдауне"""
        if user_id not in self._cache:
            return False

        last_notification = self._cache[user_id]
        current_time = time.time()

        # Если прошло меньше времени кулдауна, пользователь на кулдауне
        return (current_time - last_notification) < COOLDOWN_SECONDS

    def add_user_to_cache(self, user_id: int):
        """Добавляет пользователя в кэш с текущим временем"""
        self._cache[user_id] = time.time()

    def get_remaining_cooldown(self, user_id: int) -> Optional[int]:
        """Возвращает оставшееся время кулдауна в секундах"""
        if user_id not in self._cache:
            return None

        last_notification = self._cache[user_id]
        current_time = time.time()
        elapsed = current_time - last_notification

        if elapsed >= COOLDOWN_SECONDS:
            return None

        return int(COOLDOWN_SECONDS - elapsed)

    def cleanup_expired(self):
        """Удаляет просроченные записи из кэша"""
        current_time = time.time()
        expired_users = []

        for user_id, timestamp in self._cache.items():
            if (current_time - timestamp) >= COOLDOWN_SECONDS:
                expired_users.append(user_id)

        for user_id in expired_users:
            del self._cache[user_id]

        return len(expired_users)

    def get_cache_info(self) -> dict:
        """Возвращает информацию о состоянии кэша"""
        return {
            "total_users": len(self._cache),
            "cache_entries": {
                user_id: {
                    "timestamp": timestamp,
                    "remaining_seconds": self.get_remaining_cooldown(user_id)
                }
                for user_id, timestamp in self._cache.items()
            }
        }


class EnhancedDiscordTelegramBot(commands.Bot):
    def __init__(self):
        # Настройка интентов для Discord бота
        intents = discord.Intents.default()
        intents.voice_states = True
        intents.guilds = True
        intents.members = True

        super().__init__(command_prefix='!', intents=intents)

        # Инициализация кэша уведомлений
        self.notification_cache = UserNotificationCache()

        # Статистика
        self.stats = {
            "total_connections": 0,
            "notifications_sent": 0,
            "duplicates_prevented": 0,
            "ignored_channels": 0
        }

    async def send_telegram_message(self, message: str) -> bool:
        """Отправляет сообщение в Telegram чат"""
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        data = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML"
        }

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(url, json=data) as response:
                    if response.status == 200:
                        print(f"✅ Уведомление отправлено: {message[:50]}...")
                        self.stats["notifications_sent"] += 1
                        return True
                    else:
                        print(f"❌ Ошибка Telegram API: {response.status}")
                        return False
            except Exception as e:
                print(f"❌ Исключение при отправке в Telegram: {e}")
                return False

    async def on_ready(self):
        """Событие готовности бота"""
        print(f'🤖 Discord бот подключен как {self.user}')
        print(f'📡 Отслеживаю {len(VOICE_CHANNELS)} голосовых каналов')
        print(f'⏰ Кулдаун уведомлений: {COOLDOWN_SECONDS // 60} минут')

        # Запуск периодической очистки кэша
        self.cleanup_cache.start()

        # Отправляем уведомление о запуске
        startup_message = (
            f"""
🚀 <b>Расширенный Discord-Telegram бот запущен!</b>
📊 Отслеживается каналов: {len(VOICE_CHANNELS)}
⏰ Кулдаун уведомлений: {COOLDOWN_SECONDS // 60} минут
"""
        )
        await self.send_telegram_message(startup_message)

    async def on_voice_state_update(self, member, before, after):
        """Событие изменения голосового состояния пользователя"""
        # Игнорируем ботов
        if member.bot:
            return

        # Проверяем подключение к одному из отслеживаемых каналов
        joined_tracked_channel = (
                (before.channel is None or before.channel.id not in VOICE_CHANNELS) and
                (after.channel is not None and after.channel.id in VOICE_CHANNELS)
        )

        if joined_tracked_channel:
            self.stats["total_connections"] += 1

            # Проверяем кулдаун пользователя
            if self.notification_cache.is_user_on_cooldown(member.id):
                remaining = self.notification_cache.get_remaining_cooldown(member.id)
                self.stats["duplicates_prevented"] += 1

                print(f"🔄 {member.display_name} на кулдауне еще {remaining} сек")
                return

            # Получаем информацию о канале и сервере
            channel_name = after.channel.name
            server_name = after.channel.guild.name
            current_time = datetime.now().strftime("%H:%M:%S")

            # Формируем сообщение
            message = (
                f"""
🔊 <b>Подключение к голосовому каналу!</b>
👤 <b>Пользователь:</b> {member.display_name}
⏰ <b>Время:</b> {current_time}
"""
            )

            # Отправляем уведомление
            success = await self.send_telegram_message(message)

            if success:
                # Добавляем пользователя в кэш
                self.notification_cache.add_user_to_cache(member.id)
                print(f"👤 {member.display_name} подключился к {channel_name}")
            else:
                print(f"❌ Не удалось отправить уведомление для {member.display_name}")

        # Отслеживаем отключения от отслеживаемых каналов (опционально)
        elif (before.channel is not None and before.channel.id in VOICE_CHANNELS and
              (after.channel is None or after.channel.id not in VOICE_CHANNELS)):

            # Можно добавить уведомления об отключениях, но обычно это не нужно
            print(f"👋 {member.display_name} отключился от {before.channel.name}")

    @tasks.loop(minutes=5)  # Запуск каждые 5 минут
    async def cleanup_cache(self):
        """Периодическая очистка просроченных записей кэша"""
        try:
            cleaned = self.notification_cache.cleanup_expired()
            if cleaned > 0:
                print(f"🧹 Очищено {cleaned} просроченных записей из кэша")
        except Exception as e:
            print(f"❌ Ошибка при очистке кэша: {e}")

    @cleanup_cache.before_loop
    async def before_cleanup_cache(self):
        """Ждем готовности бота перед запуском очистки"""
        await self.wait_until_ready()

    # Команды для администрирования (опционально)
    @commands.command(name='stats')
    @commands.has_permissions(administrator=True)
    async def show_stats(self, ctx):
        """Показывает статистику работы бота"""
        cache_info = self.notification_cache.get_cache_info()

        embed = discord.Embed(
            title="📊 Статистика бота",
            color=discord.Color.blue()
        )

        embed.add_field(
            name="🔢 Общая статистика",
            value=(
                f"Всего подключений: {self.stats['total_connections']}\\n"
                f"Уведомлений отправлено: {self.stats['notifications_sent']}\\n"
                f"Дубликатов предотвращено: {self.stats['duplicates_prevented']}"
            ),
            inline=False
        )

        embed.add_field(
            name="💾 Кэш уведомлений",
            value=f"Пользователей в кэше: {cache_info['total_users']}",
            inline=False
        )

        await ctx.send(embed=embed)

    @commands.command(name='cache_clear')
    @commands.has_permissions(administrator=True)
    async def clear_cache(self, ctx):
        """Очищает кэш уведомлений"""
        before_count = len(self.notification_cache._cache)
        self.notification_cache._cache.clear()

        await ctx.send(f"🧹 Кэш очищен. Удалено записей: {before_count}")


# Основная функция запуска
async def main():
    """Главная асинхронная функция"""
    bot = EnhancedDiscordTelegramBot()

    try:
        print("🚀 Запуск расширенного Discord-Telegram бота...")
        await bot.start(DISCORD_TOKEN)
    except KeyboardInterrupt:
        print("\\n🛑 Получен сигнал остановки...")
    except Exception as e:
        print(f"❌ Критическая ошибка: {e}")
    finally:
        print("👋 Завершение работы бота...")
        await bot.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\\n👋 Бот остановлен пользователем")