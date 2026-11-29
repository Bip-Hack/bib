from pathlib import Path
from moonshine_voice.download import download_model_from_info,find_model_info
from moonshine_voice.moonshine_api import ModelArch
from models import DATA
p,a=download_model_from_info(find_model_info('en',ModelArch.SMALL_STREAMING),cache_root=DATA/'models/moonshine'); print(p,a)
(DATA/'moon-location.txt').write_text(str(Path(p).relative_to(DATA)))
