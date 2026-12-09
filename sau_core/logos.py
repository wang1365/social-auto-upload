"""Local Logo library. PNG revisions are immutable so queued jobs remain reproducible."""
import base64
import json
import re
import struct
import uuid
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_LOGO_STYLE = {
    'text': '阿拉斯加牛', 'template': 'alpine', 'foreground': '#FFFFFF',
    'accent': '#67E8F9', 'background': '#123047', 'backgroundEnabled': False,
}
DEFAULT_ID = '00000000000000000000000000000001'


class LogoLibrary:
    def __init__(self, home):
        self.root = Path(home) / 'logoFile'

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)
        marker = self.root / '.initialized'
        if marker.exists():
            return
        # Called once during application startup, never by API-schema export.
        image = Path(__file__).parent / 'assets' / 'alaska-bull.png'
        self.save({'name': '阿拉斯加牛 · 冰川山峰', 'style': DEFAULT_LOGO_STYLE,
            'image': 'data:image/png;base64,' + base64.b64encode(image.read_bytes()).decode()}, DEFAULT_ID)
        marker.touch()

    @staticmethod
    def identifier(value):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value):
            raise ValueError('Logo 标识无效')
        return value

    def get(self, logo_id):
        path = self.root / (self.identifier(logo_id) + '.json')
        if not path.is_file():
            raise KeyError('Logo 不存在，请重新选择')
        return json.loads(path.read_text(encoding='utf-8'))

    def list(self):
        return sorted((json.loads(p.read_text(encoding='utf-8')) for p in self.root.glob('*.json')),
            key=lambda row: row['updated_at'], reverse=True)

    def path(self, asset_id):
        path = (self.root / (self.identifier(asset_id) + '.png')).resolve()
        if path.parent != self.root.resolve() or not path.is_file():
            raise ValueError('Logo 图片不存在，请在 Logo 水印中重新制作')
        return path

    def validate_config(self, config):
        if config.get('logoEnabled'):
            self.path(config['logoOverlay']['assetId'])
        return config

    def save(self, body, logo_id=None):
        import cv2
        import numpy as np

        previous = self.get(logo_id) if logo_id and (self.root / (self.identifier(logo_id) + '.json')).exists() else None
        image = body['image']
        if not image.startswith('data:image/png;base64,'):
            raise ValueError('Logo 必须为 PNG 图片')
        try:
            data = base64.b64decode(image.split(',', 1)[1], validate=True)
            if len(data) > 2 * 1024 * 1024 or data[:8] != b'\x89PNG\r\n\x1a\n':
                raise ValueError()
            width, height = struct.unpack('>II', data[16:24])
            if not 16 <= width <= 2048 or not 16 <= height <= 2048 or width * height > 2_000_000:
                raise ValueError()
            pixels = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
            if pixels is None or pixels.ndim != 3 or pixels.shape[2] not in {3, 4}:
                raise ValueError()
            if pixels.shape[2] == 4 and not np.any(pixels[:, :, 3]):
                raise ValueError()
            ok, encoded = cv2.imencode('.png', pixels)
            if not ok:
                raise ValueError()
        except (ValueError, TypeError, struct.error, cv2.error):
            raise ValueError('Logo 图片无效，尺寸需为 16–2048 像素且不超过 2 MB') from None
        asset_id = uuid.uuid4().hex
        stamp = datetime.now(timezone.utc).isoformat()
        row = {'id': logo_id or uuid.uuid4().hex, 'name': body['name'], 'style': dict(body['style']),
            'asset_id': asset_id, 'width': width, 'height': height,
            'created_at': previous['created_at'] if previous else stamp, 'updated_at': stamp}
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / (asset_id + '.png')).write_bytes(encoded.tobytes())
        temporary = self.root / (row['id'] + '.partial')
        temporary.write_text(json.dumps(row, ensure_ascii=False), encoding='utf-8')
        temporary.replace(self.root / (row['id'] + '.json'))
        return row

    def remove(self, logo_id):
        self.get(logo_id)
        (self.root / (logo_id + '.json')).unlink()
        # Retain immutable PNGs referenced by settings, task history and retries.
