import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import Button, View
import hashlib
import logging
import json
import os

# Set up logging
logging.basicConfig(level=logging.INFO)

# Bot setup
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

# Cache webhooks per channel
webhooks = {}

# Trial channel ID
TRIAL_CHANNEL_ID = 1462536608866894116

# Files for persistent storage
TRACKING_FILE = "anon_tracking.json"
CUSTOM_NAMES_FILE = "custom_anon_names.json"
VOTES_FILE = "votes.json"
VOTING_MESSAGES_FILE = "voting_messages.json"
TRIAL_STATE_FILE = "trial_state.json"

def load_json_file(filename):
    """Load data from JSON file"""
    if os.path.exists(filename):
        try:
            with open(filename, 'r') as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {}
    return {}

def save_json_file(filename, data):
    """Save data to JSON file"""
    with open(filename, 'w') as f:
        json.dump(data, f, indent=2)

# Load persistent data
anon_tracking = load_json_file(TRACKING_FILE)
custom_anon_names = load_json_file(CUSTOM_NAMES_FILE)
votes_data = load_json_file(VOTES_FILE)
voting_messages = load_json_file(VOTING_MESSAGES_FILE)
trial_state = load_json_file(TRIAL_STATE_FILE)  # {guild_id: {on_trial_user_id, message_count, trial_votes, trials_today, voting_enabled}}

async def get_webhook(channel):
    """Get or create webhook for a channel"""
    if channel.id in webhooks:
        return webhooks[channel.id]
    
    try:
        channel_webhooks = await channel.webhooks()
        for wh in channel_webhooks:
            if wh.user == bot.user:
                webhooks[channel.id] = wh
                return wh
    except discord.Forbidden:
        return None
    
    try:
        webhook = await channel.create_webhook(name="AnonBot")
        webhooks[channel.id] = webhook
        return webhook
    except discord.Forbidden:
        return None

def get_anon_id(user_id, guild_id):
    """Generate or retrieve anonymous ID for a user"""
    guild_key = str(guild_id)
    user_key = str(user_id)
    
    if guild_key in custom_anon_names and user_key in custom_anon_names[guild_key]:
        anon_id = custom_anon_names[guild_key][user_key]
    else:
        hash_input = f"{user_id}-{guild_id}-your_super_secret_salt_12345"
        hash_obj = hashlib.sha256(hash_input.encode())
        anon_id = f"Anon-{hash_obj.hexdigest()[:6]}"
    
    if guild_key not in anon_tracking:
        anon_tracking[guild_key] = {}
    anon_tracking[guild_key][anon_id] = user_key
    
    save_json_file(TRACKING_FILE, anon_tracking)
    
    return anon_id

def get_alive_members(guild):
    """Get all members with the 'Alive' role"""
    alive_role = discord.utils.get(guild.roles, name="Alive")
    if not alive_role:
        return []
    return [member for member in guild.members if alive_role in member.roles]

async def update_voting_message(guild_id):
    """Update the voting message with current vote counts"""
    guild_key = str(guild_id)
    
    if guild_key not in voting_messages:
        return
    
    voting_info = voting_messages[guild_key]
    channel_id = voting_info['channel_id']
    message_id = voting_info['message_id']
    day = voting_info['day']
    
    try:
        channel = bot.get_channel(channel_id)
        if not channel:
            return
        
        message = await channel.fetch_message(message_id)
        
        current_votes = {}
        if guild_key in votes_data and str(day) in votes_data[guild_key]:
            current_votes = votes_data[guild_key][str(day)]
        
        guild = bot.get_guild(guild_id)
        alive_members = get_alive_members(guild)
        alive_anon_ids = [get_anon_id(member.id, guild_id) for member in alive_members]
        
        vote_counts = {anon_id: [] for anon_id in alive_anon_ids}
        
        for voter_anon_id, target_anon_id in current_votes.items():
            if target_anon_id in vote_counts:
                vote_counts[target_anon_id].append(voter_anon_id)
        
        lines = [f"**Day {day}**", "**Voting:**"]
        
        for anon_id in sorted(alive_anon_ids):
            voters = vote_counts[anon_id]
            vote_count = len(voters)
            
            if vote_count == 0:
                lines.append(f"{anon_id} - 0 votes")
            elif vote_count == 1:
                voters_str = ", ".join(voters)
                lines.append(f"{anon_id} - 1 vote ({voters_str})")
            else:
                voters_str = ", ".join(voters)
                lines.append(f"{anon_id} - {vote_count} votes ({voters_str})")
        
        new_content = "\n".join(lines)
        await message.edit(content=new_content)
        
    except Exception as e:
        logging.error(f"Error updating voting message: {e}")

async def check_majority_and_start_trial(guild_id):
    """Check if anyone has majority votes and start trial"""
    guild_key = str(guild_id)
    
    if guild_key not in voting_messages:
        return
    
    # Check if voting is enabled
    if guild_key in trial_state and not trial_state[guild_key].get('voting_enabled', True):
        return
    
    voting_info = voting_messages[guild_key]
    day = voting_info['day']
    
    current_votes = {}
    if guild_key in votes_data and str(day) in votes_data[guild_key]:
        current_votes = votes_data[guild_key][str(day)]
    
    guild = bot.get_guild(guild_id)
    alive_members = get_alive_members(guild)
    alive_count = len(alive_members)
    majority = (alive_count // 2) + 1
    
    # Count votes
    vote_counts = {}
    for voter_anon_id, target_anon_id in current_votes.items():
        vote_counts[target_anon_id] = vote_counts.get(target_anon_id, 0) + 1
    
    # Check for majority
    for target_anon_id, count in vote_counts.items():
        if count >= majority:
            # Found someone with majority - start trial
            # Get user_id from anon_id
            if guild_key in anon_tracking and target_anon_id in anon_tracking[guild_key]:
                user_id = int(anon_tracking[guild_key][target_anon_id])
                await start_trial(guild_id, user_id, target_anon_id)
                return

async def start_trial(guild_id, user_id, anon_id):
    """Start a trial for a user"""
    guild_key = str(guild_id)
    guild = bot.get_guild(guild_id)
    
    trial_channel = bot.get_channel(TRIAL_CHANNEL_ID)
    if not trial_channel:
        logging.error(f"Trial channel {TRIAL_CHANNEL_ID} not found")
        return
    
    # Initialize trial state
    if guild_key not in trial_state:
        trial_state[guild_key] = {}
    
    trial_state[guild_key]['on_trial_user_id'] = user_id
    trial_state[guild_key]['on_trial_anon_id'] = anon_id
    trial_state[guild_key]['message_count'] = 0
    trial_state[guild_key]['trial_votes'] = {}
    trial_state[guild_key]['voting_enabled'] = False
    trial_state[guild_key]['trials_today'] = trial_state[guild_key].get('trials_today', 0) + 1
    save_json_file(TRIAL_STATE_FILE, trial_state)
    
    await trial_channel.send(f"**{anon_id}** is now on trial! They may send up to 7 messages or an admin can run `/endtrial`.")

@bot.event
async def on_message(message):
    """Track messages from user on trial"""
    if message.author.bot:
        return
    
    if message.channel.id != TRIAL_CHANNEL_ID:
        await bot.process_commands(message)
        return
    
    guild_key = str(message.guild.id)
    
    if guild_key in trial_state and 'on_trial_user_id' in trial_state[guild_key]:
        if message.author.id == trial_state[guild_key]['on_trial_user_id']:
            trial_state[guild_key]['message_count'] += 1
            save_json_file(TRIAL_STATE_FILE, trial_state)
            
            if trial_state[guild_key]['message_count'] >= 7:
                await end_defense(message.guild.id)
    
    await bot.process_commands(message)

async def end_defense(guild_id):
    """End the defense phase and start voting"""
    guild_key = str(guild_id)
    
    if guild_key not in trial_state or 'on_trial_anon_id' not in trial_state[guild_key]:
        return
    
    trial_channel = bot.get_channel(TRIAL_CHANNEL_ID)
    if not trial_channel:
        return
    
    anon_id = trial_state[guild_key]['on_trial_anon_id']
    
    # Create voting view
    view = TrialVotingView(guild_id)
    
    message = await trial_channel.send(
        f"**Decide the fate of {anon_id}**",
        view=view
    )
    
    trial_state[guild_key]['voting_message_id'] = message.id
    save_json_file(TRIAL_STATE_FILE, trial_state)

class TrialVotingView(View):
    def __init__(self, guild_id):
        super().__init__(timeout=None)
        self.guild_id = guild_id
    
    @discord.ui.button(label="Guilty", style=discord.ButtonStyle.red)
    async def guilty_button(self, interaction: discord.Interaction, button: Button):
        await self.handle_vote(interaction, "guilty")
    
    @discord.ui.button(label="Innocent", style=discord.ButtonStyle.green)
    async def innocent_button(self, interaction: discord.Interaction, button: Button):
        await self.handle_vote(interaction, "innocent")
    
    @discord.ui.button(label="Abstain", style=discord.ButtonStyle.blurple)
    async def abstain_button(self, interaction: discord.Interaction, button: Button):
        await self.handle_vote(interaction, "abstain")
    
    async def handle_vote(self, interaction: discord.Interaction, vote_type):
        guild_key = str(self.guild_id)
        
        if guild_key not in trial_state or 'on_trial_user_id' not in trial_state[guild_key]:
            await interaction.response.send_message("no trial active", ephemeral=True)
            return
        
        # Check if user is on trial
        if interaction.user.id == trial_state[guild_key]['on_trial_user_id']:
            await interaction.response.send_message("bro ur the one on trial", ephemeral=True)
            return
        
        # Check if user has Alive role
        alive_role = discord.utils.get(interaction.guild.roles, name="Alive")
        if not alive_role or alive_role not in interaction.user.roles:
            await interaction.response.send_message("dead people cant vote", ephemeral=True)
            return
        
        # Check if already voted
        if interaction.user.id in trial_state[guild_key]['trial_votes']:
            await interaction.response.send_message("you already voted", ephemeral=True)
            return
        
        # Record vote
        anon_id = get_anon_id(interaction.user.id, self.guild_id)
        trial_state[guild_key]['trial_votes'][interaction.user.id] = {
            'vote': vote_type,
            'anon_id': anon_id
        }
        save_json_file(TRIAL_STATE_FILE, trial_state)
        
        await interaction.response.send_message(f"**{anon_id}** has voted.", ephemeral=False)
        
        # Check if all alive players (except defendant) have voted
        guild = bot.get_guild(self.guild_id)
        alive_members = get_alive_members(guild)
        on_trial_user_id = trial_state[guild_key]['on_trial_user_id']
        
        eligible_voters = [m for m in alive_members if m.id != on_trial_user_id]
        
        if len(trial_state[guild_key]['trial_votes']) >= len(eligible_voters):
            await finalize_trial(self.guild_id)

async def finalize_trial(guild_id):
    """Finalize trial and reveal votes"""
    guild_key = str(guild_id)
    
    if guild_key not in trial_state:
        return
    
    trial_channel = bot.get_channel(TRIAL_CHANNEL_ID)
    if not trial_channel:
        return
    
    # Count votes
    guilty_count = 0
    innocent_count = 0
    abstain_count = 0
    
    # Reveal all votes
    for user_id, vote_data in trial_state[guild_key]['trial_votes'].items():
        anon_id = vote_data['anon_id']
        vote = vote_data['vote']
        
        if vote == "guilty":
            await trial_channel.send(f"**{anon_id}** voted **guilty**.")
            guilty_count += 1
        elif vote == "innocent":
            await trial_channel.send(f"**{anon_id}** voted **innocent**.")
            innocent_count += 1
        else:
            await trial_channel.send(f"**{anon_id}** voted **to abstain**.")
            abstain_count += 1
    
    # Determine outcome
    on_trial_user_id = trial_state[guild_key]['on_trial_user_id']
    on_trial_anon_id = trial_state[guild_key]['on_trial_anon_id']
    guild = bot.get_guild(guild_id)
    
    if guilty_count > innocent_count:
        # Remove Alive role
        member = guild.get_member(on_trial_user_id)
        if member:
            alive_role = discord.utils.get(guild.roles, name="Alive")
            if alive_role:
                await member.remove_roles(alive_role)
        
        await trial_channel.send(f"**{on_trial_anon_id}** has been found **guilty** with a vote of {guilty_count} guilties, {innocent_count} innocents, and {abstain_count} abstains")
        
        # Clear trial state
        trial_state[guild_key]['on_trial_user_id'] = None
        trial_state[guild_key]['on_trial_anon_id'] = None
        trial_state[guild_key]['trial_votes'] = {}
        save_json_file(TRIAL_STATE_FILE, trial_state)
        
        # Check if should end day (3 trials or 1 guilty)
        await end_day(guild_id)
    else:
        await trial_channel.send(f"**{on_trial_anon_id}** has been found **innocent** with a vote of {guilty_count} guilties, {innocent_count} innocents, and {abstain_count} abstains")
        
        # Resume voting
        trial_state[guild_key]['on_trial_user_id'] = None
        trial_state[guild_key]['on_trial_anon_id'] = None
        trial_state[guild_key]['trial_votes'] = {}
        trial_state[guild_key]['voting_enabled'] = True
        save_json_file(TRIAL_STATE_FILE, trial_state)
        
        # Check if should end day (3 trials)
        await check_end_day(guild_id)

async def check_end_day(guild_id):
    """Check if day should end (3 trials or 1 guilty)"""
    guild_key = str(guild_id)
    
    if guild_key not in trial_state:
        return
    
    trials_today = trial_state[guild_key].get('trials_today', 0)
    
    if trials_today >= 3:
        await end_day(guild_id)

async def end_day(guild_id):
    """End the voting day"""
    guild_key = str(guild_id)
    
    endC = bot.get_channel(1460077222235996301)
    if endC:
        await endC.send("**The day has ended.**")
    
    # Clear day state
    if guild_key in trial_state:
        trial_state[guild_key]['voting_enabled'] = False
        trial_state[guild_key]['trials_today'] = 0
        save_json_file(TRIAL_STATE_FILE, trial_state)

@bot.event
async def on_ready():
    """Sync slash commands when bot starts"""
    print(f'{bot.user} has connected to Discord!')
    print(f'Loaded {len(anon_tracking)} guilds from tracking')
    print(f'Loaded {len(custom_anon_names)} guilds from custom names')
    print(f'Loaded {len(votes_data)} guilds from votes')
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s)")
    except Exception as e:
        print(f"Failed to sync commands: {e}")

@bot.tree.command(name="anon", description="use this to talk!!!!!!")
@app_commands.describe(message="your message")
async def anon(interaction: discord.Interaction, message: str):
    """Send an anonymous message via webhook"""
    
    await interaction.response.defer(ephemeral=True)
    
    webhook = await get_webhook(interaction.channel)
    
    if not webhook:
        await interaction.followup.send(
            "❌ I don't have permission to create webhooks in this channel. "
            "Please ask an admin to give me the 'Manage Webhooks' permission.",
            ephemeral=True
        )
        return
    
    anon_name = get_anon_id(interaction.user.id, interaction.guild.id)
    
    try:
        await webhook.send(
            content=message,
            username=anon_name,
            avatar_url="https://cdn.discordapp.com/embed/avatars/0.png"
        )
        
        await interaction.followup.send(
            f"done",
            ephemeral=True
        )
    except Exception as e:
        await interaction.followup.send(
            f"Failed to send: {str(e)}",
            ephemeral=True
        )

@bot.tree.command(name="setanonid", description="set ur tos name")
@app_commands.describe(custom_id="ur name (not something ppl can clock as you)")
async def setanonid(interaction: discord.Interaction, custom_id: str):
    """Allow users to set custom anonymous IDs"""
    
    if len(custom_id) > 20:
        await interaction.response.send_message(
            "20 characters or less pls",
            ephemeral=True
        )
        return
    
    if not custom_id.replace('-', '').replace('_', '').isalnum():
        await interaction.response.send_message(
            "only letters numbers hyphens underscores pls",
            ephemeral=True
        )
        return
    
    guild_key = str(interaction.guild.id)
    user_key = str(interaction.user.id)
    
    if guild_key not in custom_anon_names:
        custom_anon_names[guild_key] = {}
    
    for uid, name in custom_anon_names[guild_key].items():
        if name == custom_id and uid != user_key:
            await interaction.response.send_message(
                f"someone already took '{custom_id}'",
                ephemeral=True
            )
            return
    
    custom_anon_names[guild_key][user_key] = custom_id
    save_json_file(CUSTOM_NAMES_FILE, custom_anon_names)
    
    if guild_key not in anon_tracking:
        anon_tracking[guild_key] = {}
    anon_tracking[guild_key][custom_id] = user_key
    save_json_file(TRACKING_FILE, anon_tracking)
    
    await interaction.response.send_message(
        f"you are now **{custom_id}**",
        ephemeral=True
    )


@bot.tree.command(name="assignanonid", description="amdin only")
@app_commands.describe(
    user="user",
    anon_id="new id"
)
@app_commands.checks.has_permissions(administrator=True)
async def assignanonid(interaction: discord.Interaction, user: discord.Member, anon_id: str):
    """Admin assigns anonymous ID to a user"""
    
    if len(anon_id) > 20:
        await interaction.response.send_message(
            "20 chars or less",
            ephemeral=True
        )
        return
    
    guild_key = str(interaction.guild.id)
    user_key = str(user.id)
    
    if guild_key not in custom_anon_names:
        custom_anon_names[guild_key] = {}
    
    for uid, name in custom_anon_names[guild_key].items():
        if name == anon_id and uid != user_key:
            await interaction.response.send_message(
                f"'{anon_id}' is already assigned to another user.",
                ephemeral=True
            )
            return
    
    custom_anon_names[guild_key][user_key] = anon_id
    save_json_file(CUSTOM_NAMES_FILE, custom_anon_names)
    
    if guild_key not in anon_tracking:
        anon_tracking[guild_key] = {}
    anon_tracking[guild_key][anon_id] = user_key
    save_json_file(TRACKING_FILE, anon_tracking)
    
    await interaction.response.send_message(
        f"{user.mention} is now {anon_id}",
        ephemeral=True
    )

@bot.tree.command(name="reveal", description="amdin only")
@app_commands.describe(anon_id="anon id to reveal")
@app_commands.checks.has_permissions(administrator=True)
async def reveal(interaction: discord.Interaction, anon_id: str):
    """Admin command to reveal anonymous user identity"""
    
    guild_key = str(interaction.guild.id)
    
    anon_id = anon_id.strip()
    
    if guild_key not in anon_tracking or anon_id not in anon_tracking[guild_key]:
        await interaction.response.send_message(
            f"No record found for `{anon_id}` in this server.\n"
            f"Make sure to use their **anonymous ID** (e.g., `Anon-a3f829` or their custom name), "
            f"not their Discord username.",
            ephemeral=True
        )
        return
    
    user_key = anon_tracking[guild_key][anon_id]
    user_id = int(user_key)
    
    try:
        user = await bot.fetch_user(user_id)
        await interaction.response.send_message(
            f"🔍 **{anon_id}** belongs to: {user.mention} ({user.name})\n"
            f"User ID: `{user_id}`",
            ephemeral=True
        )
    except discord.NotFound:
        await interaction.response.send_message(
            f"🔍 **{anon_id}** belongs to User ID: `{user_id}`\n"
            f"(User not found - they may have left the server)",
            ephemeral=True
        )

@bot.tree.command(name="revealmember", description="amdin only")
@app_commands.describe(user="user")
@app_commands.checks.has_permissions(administrator=True)
async def revealmember(interaction: discord.Interaction, user: discord.Member):
    """Admin command to find a user's anon ID"""
    
    anon_id = get_anon_id(user.id, interaction.guild.id)
    
    await interaction.response.send_message(
        f"{user.mention} is **{anon_id}**",
        ephemeral=True
    )

@bot.tree.command(name="newday", description="amdin - start new day")
@app_commands.describe(day="day")
@app_commands.checks.has_permissions(administrator=True)
async def newday(interaction: discord.Interaction, day: int):
    """Start a new voting day"""
    
    guild_key = str(interaction.guild.id)
    
    alive_members = get_alive_members(interaction.guild)
    
    if not alive_members:
        await interaction.response.send_message(
            "theyre all dead",
            ephemeral=True
        )
        return
    
    alive_anon_ids = [get_anon_id(member.id, interaction.guild.id) for member in alive_members]
    
    lines = [f"**Day {day}**", "**Voting:**"]
    for anon_id in sorted(alive_anon_ids):
        lines.append(f"{anon_id} - 0 votes")
    
    message_content = "\n".join(lines)
    
    await interaction.response.defer(ephemeral=True)
    message = await interaction.channel.send(message_content)
    
    if guild_key not in voting_messages:
        voting_messages[guild_key] = {}
    
    voting_messages[guild_key] = {
        'channel_id': interaction.channel.id,
        'message_id': message.id,
        'day': day
    }
    save_json_file(VOTING_MESSAGES_FILE, voting_messages)
    
    if guild_key not in votes_data:
        votes_data[guild_key] = {}
    votes_data[guild_key][str(day)] = {}
    save_json_file(VOTES_FILE, votes_data)
    
    # Reset trial state for new day
    if guild_key not in trial_state:
        trial_state[guild_key] = {}
    trial_state[guild_key]['voting_enabled'] = True
    trial_state[guild_key]['trials_today'] = 0
    save_json_file(TRIAL_STATE_FILE, trial_state)
    
    await interaction.followup.send(
        f"Started Day {day} voting with {len(alive_anon_ids)} alive players!",
        ephemeral=True
    )

@bot.tree.command(name="vote", description="Vote for someone")
@app_commands.describe(anon_id="votee's tos name")
async def vote(interaction: discord.Interaction, anon_id: str):
    """Cast a vote for someone"""
    
    guild_key = str(interaction.guild.id)
    
    if guild_key not in voting_messages:
        await interaction.response.send_message(
            "not day",
            ephemeral=True
        )
        return
    
    # Check if voting is enabled
    if guild_key in trial_state and not trial_state[guild_key].get('voting_enabled', True):
        await interaction.response.send_message(
            "Voting is currently disabled.",
            ephemeral=True
        )
        return
    
    voting_info = voting_messages[guild_key]
    day = voting_info['day']
    
    alive_role = discord.utils.get(interaction.guild.roles, name="Alive")
    if not alive_role or alive_role not in interaction.user.roles:
        await interaction.response.send_message(
            "❌ You must have the 'Alive' role to vote.",
            ephemeral=True
        )
        return
    
    alive_members = get_alive_members(interaction.guild)
    alive_anon_ids = [get_anon_id(member.id, interaction.guild.id) for member in alive_members]
    
    if anon_id not in alive_anon_ids:
        await interaction.response.send_message(
            f"❌ '{anon_id}' is not a valid target. They must be alive to be voted for.",
            ephemeral=True
        )
        return
    
    voter_anon_id = get_anon_id(interaction.user.id, interaction.guild.id)
    
    # Check if voting for themselves
    if voter_anon_id == anon_id:
        await interaction.response.send_message(
            "❌ You cannot vote for yourself!",
            ephemeral=True
        )
        return
    
    if guild_key not in votes_data:
        votes_data[guild_key] = {}
    if str(day) not in votes_data[guild_key]:
        votes_data[guild_key][str(day)] = {}
    
    votes_data[guild_key][str(day)][voter_anon_id] = anon_id
    save_json_file(VOTES_FILE, votes_data)
    
    await update_voting_message(interaction.guild.id)
    
    await interaction.response.send_message(
        f"✅ You voted for **{anon_id}**",
        ephemeral=True
    )
    
    # Check for majority
    await check_majority_and_start_trial(interaction.guild.id)

@bot.tree.command(name="endtrial", description="amdin - end defense phase")
@app_commands.checks.has_permissions(administrator=True)
async def endtrial(interaction: discord.Interaction):
    """Admin command to end trial defense phase"""
    
    guild_key = str(interaction.guild.id)
    
    if guild_key not in trial_state or 'on_trial_user_id' not in trial_state[guild_key]:
        await interaction.response.send_message(
            "No trial active.",
            ephemeral=True
        )
        return
    
    if trial_state[guild_key]['on_trial_user_id'] is None:
        await interaction.response.send_message(
            "Trial already in voting phase.",
            ephemeral=True
        )
        return
    
    await interaction.response.send_message(
        "done",
        ephemeral=True
    )
    
    await end_defense(interaction.guild.id)

@bot.tree.command(name="endday", description="amdin - start night")
@app_commands.checks.has_permissions(administrator=True)
async def endday_command(interaction: discord.Interaction):
    """Admin command to end the day"""
    
    await interaction.response.send_message(
        "night time",
        ephemeral=True
    )
    
    await end_day(interaction.guild.id)

@bot.tree.command(name="whisper", description="dm another player. others will know you whispered.")
@app_commands.describe(anon_id="The name of the person you want to whisper to",message="Your message to them")
async def whisper(interaction: discord.Interaction, anon_id: str, message: str):
    guild_key = str(interaction.guild.id)
    
    anon_id = anon_id.strip()
    sender_name = get_anon_id(interaction.user.id, interaction.guild.id)

    if guild_key not in anon_tracking or anon_id not in anon_tracking[guild_key]:
        await interaction.response.send_message(
            f"No record found for `{anon_id}` in this server.\n"
            f"Make sure to use their **anonymous ID** (e.g., `Anon-a3f829` or their custom name), "
            f"not their Discord username.",
            ephemeral=True
        )
        return
    
    user_key = anon_tracking[guild_key][anon_id]
    user_id = int(user_key)
    whisperC = await bot.get_channel(984126937029050468)
    receiver = await bot.fetch_user(user_id)
    await receiver.send(f"{sender_name} whispers to you: \n{message}")
    await whisperC.send(f"{sender_name} whispers to {anon_id}:\n{message}")
    genC = bot.get_channel(1460077222235996301)
    if genC:
        await genC.send(f"**{sender_name}** is whispering to **{anon_id}**")

@bot.tree.command(name="sync", description="[ADMIN] Sync commands")
@app_commands.checks.has_permissions(administrator=True)
async def sync(interaction: discord.Interaction):
    """Manually sync slash commands"""
    try:
        # For guild-specific sync (instant):
        synced = await bot.tree.sync(guild=discord.Object(id=interaction.guild.id))
        await interaction.response.send_message(
            f"✅ Synced {len(synced)} command(s) to this guild",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(
            f"❌ Failed to sync: {e}",
            ephemeral=True
        )

# Run the bot
if __name__ == "__main__":
  #
    # Replace with your bot token
    TOKEN = "MTQ2MDA3NzQ0NzA5NjgzMjIzNA.GOffo2.Qp4tWdVzEnSvZ3KBtY6WRbqwWAEEhzX4Z-x3MQ"
    bot.run(TOKEN)