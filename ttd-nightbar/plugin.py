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
        {"type": "text", "text": "幸运转盘（拖拽滑动/自定义/接龙炸弹）、真心话大冒险（自加题目/抽搭档）2–12 人，国王牌（换指令/自拟）3–12 人，成人飞行棋蛇形36格 2–8 人。"}
    ]}
