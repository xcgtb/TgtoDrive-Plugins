"""聚会喝酒小游戏：转盘、国王牌、真心话大冒险、骰子猜大小。"""
import random

PUNISHMENTS = [
    "喝一杯 🍺",
    "喝半杯 🍻",
    "指定一个人喝 👉",
    "全场一起喝 🎉",
    "逃过一劫，免喝 😎",
    "喝两杯 🍺🍺",
    "和左边的人干杯 🤝",
    "真心话或喝一杯 💬",
]


def run(params, context):
    pick = random.choice(PUNISHMENTS)
    msg = "🍻 惩罚抽中：%s" % pick
    ui = [
        {"type": "heading", "text": "🍻 喝酒小游戏"},
        {"type": "alert", "text": msg, "style": {"tone": "success"}},
        {"type": "text", "text": "完整玩法在侧边栏「喝酒小游戏」：转盘、国王牌、真心话大冒险、骰子猜大小、成人走步棋，底部可记杯数、随机点名。"},
    ]
    return {"message": msg, "ui": ui}
