# token = MTQ1OTk4MzUyMDM0MzY1ODUzNg.Gq2yYC.wFLk6MzWzJL273hlyyYsx7bwYMCoMJfUbqmlzE
import discord
from discord.ext import commands
print(discord.__version__)
TOKEN = 'MTQ1OTk4MzUyMDM0MzY1ODUzNg.Gq2yYC.wFLk6MzWzJL273hlyyYsx7bwYMCoMJfUbqmlzE'
linked_User = ''
intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix='&', intents=intents)

@bot.event
async def on_ready():
    print(f'We have logged in as {bot.user}')

@bot.event
async def on_message(message):
    global linked_User
    await bot.process_commands(message)
    if message.author == bot.user:
        return
    if linked_User == '':
        await message.channel.send('Error: No user linked!')
    else:
        if message.author.id == linked_User:
            text = message.content
            channel = message.channel
            await message.delete()
            await channel.send(text)
        
    try:
        await message.channel.send(f'{message.author.name} sent {message.content}')
    except:
        pass

    

@bot.command()
async def pong(ctx):
    await ctx.send('p')
    print('okping')

@bot.command()

async def link(ctx,bot_id: int,person: discord.Member):
    global linked_User
    if linked_User != '':
        await ctx.send("Error: There's already a user linked to this bot!")
        return
    linked_User = person.id
    print(linked_User)
    await ctx.send(f'Bot ID: {bot_id}, Person: {person.mention}')

bot.run(TOKEN)
