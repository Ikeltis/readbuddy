"""构建镜像时运行：下载模型和 28 个英语音色到 HF_HOME，再各合成一句试一下（确保运行时不需要再下载任何东西）。"""
from huggingface_hub import hf_hub_download

from core import REPO_ID, VOICES

for name in ['config.json', 'kokoro-v1_0.pth', *(f'voices/{v}.pt' for v in VOICES)]:
    hf_hub_download(REPO_ID, name)

from kokoro import KModel, KPipeline  # noqa: E402

model = KModel(repo_id=REPO_ID).eval()
for lc, voice in (('a', 'af_heart'), ('b', 'bf_emma')):
    pipe = KPipeline(lang_code=lc, repo_id=REPO_ID, model=model)
    n = sum(len(r.audio) for r in pipe('It was 5:10 a.m. when I woke up.', voice=voice, split_pattern=None)
            if r.audio is not None)
    assert n > 0, f'{voice} 没有合成出音频'
    print(f'{voice}: {n / 24000:.2f}s')
