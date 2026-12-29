# Chitti Desktop — Python / LangGraph / OpenRouter

A personal assistant for your Mac: text and optional voice commands, local action execution, task management, planning and drafting. Streamlit is the default UI and FastAPI is available for a separate React/Angular frontend.

## Run locally on macOS

Use Python 3.12 and open Terminal in this extracted folder.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
```

Edit **.env**: add your OpenRouter API key, leave `CHITTI_ENABLE_DESKTOP=1`, and select a model. Never commit .env. The default text model is `openai/gpt-6-luna`, a paid low-cost model supporting structured outputs, accessed through OpenRouter (no separate OpenAI account/API key). For free-only experiments set `OPENROUTER_MODEL=openrouter/free`; availability and rate limits vary. No automatic paid fallback is configured. Voice transcription uses a separate model (`openai/whisper-large-v3` by default); ensure it is available and check pricing. The OpenRouter key can also be entered in the private Streamlit sidebar.

```sh
python -m streamlit run app.py --server.address 127.0.0.1
```

Open http://localhost:8501. Do not expose this local control interface to the internet. Grant only narrowly scoped macOS permissions when prompted.

## Try these commands (voice or text)

| Command | Behavior |
|---|---|
| Open YouTube | Launch browser |
| Open YouTube and play peaceful piano | Open YouTube search; select a result yourself |
| Search YouTube for Python LangGraph | Search in browser |
| Play lo-fi beats on Spotify | Search Spotify; select a result to play |
| Search Apple Music for jazz classics | Search Apple Music; select a result to play |
| Play a video on Vimeo | Search Vimeo; select a result to play |
| Play https://www.youtube.com/watch?v=VIDEO_ID | Open the supplied video link |
| Open https://www.redbus.in | Open any supplied HTTP(S) website URL |
| Search buses from Delhi to Jaipur on redbus.in | Open public web results restricted to that website |
| Open Chrome | Launch Chrome |
| Open IntelliJ | Launch IntelliJ IDEA if installed |
| Open Calculator | Launch Calculator |
| Set volume to 30% | Adjust system volume |
| Find documents Java | Search Documents, Downloads and Desktop for up to 20 filenames, after approval |
| Create folder Downloads/Java | Preview and create an empty folder after approval |
| Move all files from Downloads to Downloads/Java | Preview and move visible, regular top-level files into a new or existing folder |
| Create a folder named Java in Downloads and move all files into it | Create the folder and move files in one approved operation |
| Move all PDF files from Downloads to Documents/Java | Preview and move only PDFs, with approval |
| Delete file notes.txt from Downloads | Show the exact file and permanently delete it only after approval |
| Delete all PDF files from Downloads | Show every matching top-level PDF; delete only after approval |
| Create Python project Demo | After approval, create ~/ChittiProjects/Demo/main.py and README.md; never overwrite |
| Add Study Python | Review and approve task-list modification |
| Draft a leave email | Draft only; no sending |
| Plan interview preparation | AI plan |

Explicit supported website and app launches and volume changes need no separate approval. File searching, empty-folder creation, file moves, file deletion, project creation, task changes and any *inferred* desktop action require approval through LangGraph's interrupt. The combined create-folder-and-move workflow is one approved operation. File moves and deletions are limited to Downloads, Documents and Desktop and at most 200 regular top-level files per operation; no directories, symlinks or hidden files are moved or deleted. Moves do not overwrite existing files. Deletion is permanent (not moved to Trash); the review lists every exact filename and rechecks the approved file snapshot before acting. A changed preview causes the operation to stop without deleting. Mid-operation filesystem errors may result in partial completion, which the response reports. Back up important files before reorganizing or deleting. The agent cannot execute generated shell commands, access unrestricted files, send emails, purchase items or shut down the computer. Browser actions do not bypass sign-ins or autoplay policies.

Media search supports YouTube, YouTube Music, Spotify, Apple Music and Vimeo through their web search pages, which macOS may open in a browser or associated app. Chitti does not search arbitrary installed applications, scrape results, bypass sign-in, or force autoplay; select a result in the provider to start playback. A direct video URL can be opened with a `Play <URL>` command.

For other websites, `Open <URL>` opens the supplied HTTP(S) URL. `Search <terms> on <URL-or-domain>` opens a public web search restricted to that domain. This is not a site's internal search. The private browser assistant below can help with ordinary form fields, but the user must sign in and submit the form themselves.

### Private browser assistant

In the local Mac app, expand **Private browser assistant**, enter an HTTPS URL, and open it in the separate temporary Chromium window. Log in by typing directly into that browser; never paste credentials into chat or the assistant fields. Chitti lists visible ordinary form fields and can fill the values you enter after you confirm the page and fields. Passwords, payment details, verification codes and read-only fields are excluded. It never clicks Submit, logs in for you, or sends browser field values to OpenRouter. Review the page and submit it yourself. Closing the browser clears its temporary profile, cookies and login session. This feature is local-only and requires `CHITTI_ENABLE_DESKTOP=1` on macOS; install the Chromium runtime with `python -m playwright install chromium` after installing project requirements.

You can also use local-only chat commands after opening/signing in to the site in the private browser: `Browser fill https://redbus.in | From=Delhi; To=Jaipur` previews fields matching those labels, then waits for your in-app confirmation. `Browser search https://redbus.in | From=Delhi; To=Jaipur` previews the same fields and, after confirmation, selects city suggestions and clicks the site's Search buses button. Chitti also accepts `Search buses from Delhi to Jaipur on redbus.in`. A stop name such as `Ganapavaram Bus Stand` is reduced to the city query `Ganapavaram` if that is what the site suggests; choose the exact boarding/drop stop later in the results if offered. If multiple city/stop suggestions match, Chitti stops and lists choices rather than guessing. For a normal search box, use `Browser search https://example.com | schedule lookup`. Same-site requests reuse the private browser session. Values from these exact command forms are not added verbatim to chat history or sent to the AI model. Booking, payment, login, and other non-search submissions are never clicked.

The local actions above can work without an API key, but natural-language routing beyond the supported patterns and voice transcription require a valid OpenRouter key. A model failure will show an error class/status without printing credentials. The supervisor uses one bounded, structured model call (up to 1,400 output tokens) for classification plus answer/proposal, then validated local specialists execute actions. Explicit commands make zero LLM calls. Models must support JSON schema structured outputs.

## Cloud and desktop are different

Streamlit Community Cloud runs on a remote server, not your Mac. It can host the chatbot and task-management features; **desktop control is unavailable there**. Do not set CHITTI_ENABLE_DESKTOP in cloud settings. For local permissions, launch Streamlit on your Mac. A cloud frontend plus authenticated local helper is a possible future architecture, not implemented here. Do not expose the executor through public port forwarding.

## Optional backend (React/Angular)
Install:
```sh
python -m pip install -r requirements-api.txt
```
Set CHITTI_TOKEN to a strong random secret (at least 32 characters) in .env. Generate one with `python -c 'import secrets; print(secrets.token_hex(32))'`. Keep it private.
```sh
python -m uvicorn api:app --host 127.0.0.1 --port 8000 --workers 1
```
Both the Streamlit app and this optional API can operate locally; they have independent session state. Only use a trusted same-origin backend proxy, not a token embedded in browser JS. API: POST /chat with {"prompt":"Open YouTube"}, POST /decision with {"id":"<review id>","approve":true}, GET /state. Use Authorization: Bearer <CHITTI_TOKEN> on each call. Never approve automatically. OpenRouter receives messages sent for AI routing/generation and voice transcription; direct desktop commands are parsed locally. Avoid sending private data in model prompts.

## Checks
```sh
python -m unittest -v
python check_api.py
python -m ruff check .
```
Automated tests mock macOS commands and model calls, exercise approval/rejection, verify file moves and deletions, path restrictions, conflict detection and changed previews in temporary folders, and verify explicit commands do not use the model. They do not control your Mac, test an individual live API key, or establish model availability. Verify local action execution on your own Mac before relying on it. State is session-only. Voice depends on microphone permission and model access. Streamlit test utilities may emit a ScriptRunContext log warning.
