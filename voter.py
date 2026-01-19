import discord
from discord import app_commands
from discord.ext import commands

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

@bot.tree.command(name="test", description="Test command")
async def test(interaction: discord.Interaction):
    await interaction.response.send_message("Test works!", ephemeral=True)

@bot.event
async def on_ready():
    print(f'{bot.user} has connected to Discord!')
    print(f'Bot tree commands: {len(bot.tree.get_commands())}')
    
    for cmd in bot.tree.get_commands():
        print(f"  Found command: {cmd.name}")
    
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s)")
    except Exception as e:
        print(f"Failed to sync: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    TOKEN = "MTQ2MDA3NzQ0NzA5NjgzMjIzNA.GOffo2.Qp4tWdVzEnSvZ3KBtY6WRbqwWAEEhzX4Z-x3MQ"  # Replace with your actual token
    bot.run(TOKEN)