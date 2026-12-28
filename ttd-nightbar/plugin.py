"""Nightbar party games live entirely in the sidebar. No user data is read or stored."""


def handle_page_action(action, payload, context):
    if action == "guide":
        return run({}, context)
    return {"message": "未知操作"}


def run(params, context):
    message = "请打开侧边栏「夜航酒馆」，选择游戏并设置玩家。"
    return {"message": message, "ui": [
        {"type": "heading", "text": "夜航酒馆"},
        {"type": "text", "text": message},
        {"type": "text", "text": "幸运转盘与真心话大冒险 2–12 人，成人飞行棋 2–8 人。两人心跳局可互写秘密邀请。"}
    ]}
