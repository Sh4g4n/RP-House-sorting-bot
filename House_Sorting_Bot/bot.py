import os
import json
import secrets
import discord
from discord.ext import commands
from aiohttp import web

with open("config.json", "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

TOKEN = os.getenv("DISCORD_TOKEN")
PORT = CONFIG.get("port", 8080)
PUBLIC_URL = CONFIG.get("public_url", f"http://localhost:{PORT}").rstrip("/")

# In-memory active sessions: { token: { user_id, guild_id, channel_id, username } }
ACTIVE_SESSIONS = {}

intents = discord.Intents.default()
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"Logged in as {bot.user} | Web server running on port {PORT}")


@bot.tree.command(name="sort", description="Open the house sorting quiz in your browser")
async def sort_cmd(interaction: discord.Interaction):
    token = secrets.token_urlsafe(16)
    ACTIVE_SESSIONS[token] = {
        "user_id": interaction.user.id,
        "guild_id": interaction.guild.id,
        "channel_id": interaction.channel.id,
        "username": interaction.user.display_name,
    }
    url = f"{PUBLIC_URL}/sort?token={token}"

    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Enter the Sorting Quiz", url=url, style=discord.ButtonStyle.link))

    await interaction.response.send_message(
        "Click the button below to open your personal sorting quiz in the browser:",
        view=view,
        ephemeral=True,
    )


# ---------------- WEB SERVER ROUTES ---------------- #

async def handle_index(request):
    return web.FileResponse("web/index.html")


async def handle_get_config(request):
    token = request.query.get("token")
    if not token or token not in ACTIVE_SESSIONS:
        return web.json_response({"error": "Invalid or expired sorting link."}, status=403)

    session = ACTIVE_SESSIONS[token]
    return web.json_response({
        "username": session["username"],
        "houses": CONFIG["houses"],
        "questions": CONFIG["questions"],
    })


async def handle_submit_result(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    token = data.get("token")
    house_key = data.get("house_key")
    percentages = data.get("percentages", {})

    if not token or token not in ACTIVE_SESSIONS:
        return web.json_response({"error": "Invalid or already used token."}, status=403)

    if house_key not in CONFIG["houses"]:
        return web.json_response({"error": "Invalid house."}, status=400)

    session = ACTIVE_SESSIONS.pop(token)  # Consume token immediately
    house_info = CONFIG["houses"][house_key]

    guild = bot.get_guild(session["guild_id"])
    if guild:
        member = guild.get_member(session["user_id"])
        role = guild.get_role(int(house_info["role_id"]))
        if member and role:
            try:
                await member.add_roles(role, reason="House Sorting Wheel")
            except discord.Forbidden:
                print(f"Missing permissions to assign role {role.name}")

        channel = guild.get_channel(session["channel_id"])
        if channel:
            color_int = int(house_info["color"].lstrip("#"), 16)
            odds_lines = [
                f"**{CONFIG['houses'][k]['name']}:** {v:.1f}%"
                for k, v in percentages.items()
                if k in CONFIG["houses"]
            ]
            embed = discord.Embed(
                title=f"The Wheel Has Spoken — {house_info['name']}!",
                description=f"<@{session['user_id']}> has been sorted into **{house_info['name']}**.",
                color=color_int,
            )
            embed.add_field(name="Final Wheel Odds", value="\n".join(odds_lines), inline=False)
            await channel.send(embed=embed)

    return web.json_response({"status": "ok", "house": house_info["name"]})


async def start_web_and_bot():
    app = web.Application()
    app.router.add_get("/sort", handle_index)
    app.router.add_get("/api/config", handle_get_config)
    app.router.add_post("/api/result", handle_submit_result)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    import asyncio
    asyncio.run(start_web_and_bot())