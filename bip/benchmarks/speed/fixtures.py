"""Build synthetic, non-executing Mac desktop fixtures (no personal screen data)."""
import json
from pathlib import Path
D=Path(__file__).resolve().parent
spec=[
('open_app','Open an installed application by its display name, bringing its main window to the front.', [('name','string','Name as shown in Applications.')]),
('set_volume','Set the output volume on the current audio device. Zero silences playback.', [('percent','integer','Volume as a percentage from zero to one hundred.')]),
('find_files','Search local file names inside a folder and return matching paths.', [('query','string','Part of the file name to look for.'),('folder','string','Folder in which to begin the search.')]),
('create_reminder','Add an item to the default Reminders list. Use a local due date if specified.', [('title','string','Short title of the new reminder.'),('due','string','Optional local date and time in ISO format.')]),
('open_url','Open a web address in the default browser.', [('url','string','Complete HTTP or HTTPS address to navigate to.')]),
('click','Click one element of the front window using its reference from the current screen list.', [('ref','string','Reference of the visible element, such as e18.')]),
('type','Enter text into an editable field in the current window.', [('ref','string','Reference of the editable field.'),('text','string','Literal text to enter into the field.')]),
('scroll','Scroll within the frontmost window in the given direction.', [('direction','string','Which direction to move the viewport.')]),
('press_key','Press a key or shortcut in the active application.', [('shortcut','string','Key names joined with plus signs, for example Command+F.')]),
('switch_window','Bring a currently open window to the foreground.', [('title','string','Window title as listed by the application.')]),
('list_windows','List visible windows and their application names in front-to-back order.', []),
('read_screen','Return a compact accessibility list of visible elements and fresh references.', []),
('show_in_finder','Reveal a local file or folder in Finder without opening it.', [('path','string','Absolute path of the item to reveal.')]),
('set_brightness','Change the brightness of the built-in display.', [('percent','integer','Target brightness from zero to one hundred.')]),
('play_pause','Toggle playback in the active media application.', []),
('search_web','Open a browser search for the given words.', [('query','string','Words to send to the default search provider.')]),
('new_note','Create a note in the default Notes folder.', [('title','string','Title for the new note.'),('body','string','Plain text contents of the note.')]),
('set_timer','Start a countdown timer in Clock.', [('minutes','integer','Duration of the timer in whole minutes.'),('label','string','Optional label to identify the timer.')])]
tools=[]
for name,desc,fields in spec:
    props={key:{'type':typ,'description':d} for key,typ,d in fields}
    if 'percent' in props: props['percent'].update(minimum=0,maximum=100)
    if 'direction' in props: props['direction']['enum']=['up','down','left','right']
    tools.append({'type':'function','function':{'name':name,'description':desc,'parameters':{'type':'object','properties':props,'required':[k for k,t,d in fields if not d.startswith('Optional')],'additionalProperties':False}}})
(D/'tools.json').write_text(json.dumps(tools,indent=2)+'\n')
rows=[('window','Video Library'),('link','Home'),('link','Shorts'),('link','Subscriptions'),('link','History'),('link','Watch later'),('button','Notifications'),('searchbox','Search videos'),('button','Search'),('button','Filters'),('heading','Recommended videos')]
titles=['A walk through the winter market','Building a tiny desktop speaker','Blue hour at the canal','Sketching the station in ink','A day with the museum clockmaker','Field notes from the garden','Why the old bridge still stands','Recording birds before sunrise','Restoring a pocket radio','How to bake rye rolls','Night trains across the valley','Drawing faces from memory','The last ferry on the lake','Inside a small letterpress shop','Packing for a weekend hike','Color grading a city portrait','Touring the observatory','First snow on the rooftops','From seed to kitchen herb','Learning a new piano piece']
for i,t in enumerate(titles[:15]): rows.extend([('link',t),('text',f'{3+i}:24 · Studio {i%5+1}'),('button',f'More options for {t}'),('button',f'Save video {i+1} to playlist')])
(D/'screen.txt').write_text(''.join(f'- {role} "{name}" [ref=e{i}]\n' for i,(role,name) in enumerate(rows,1)))
