from __future__ import annotations

from enum import StrEnum
from typing import Any


class Language(StrEnum):
    JA = "ja"
    EN = "en"
    ZH_CN = "zh-CN"


TRANSLATIONS: dict[Language, dict[str, str]] = {
    Language.JA: {
        "guided_back_confirm": "裏面確定",
        "guided_back_capture_error": (
            "取得できませんでした。カード全体が枠内に収まっているか確認し、もう一度「裏面確定」を押してください。"
        ),
        "guided_wait_camera": "カメラを開始して登録を進めます",
        "guided_wait_camera_instructions": (
            "カメラ起動後、カード登録と裏面の取得を順番に進めます。"
        ),
        "guided_front": "1 / 2　カードの登録",
        "guided_front_instructions": (
            "中央の点線枠内に、表向きのカードを1枚置いて手を離して"
            "ください。静止したカードを確認すると自動で次へ進みます。"
        ),
        "guided_back": "2 / 2　裏面の登録",
        "guided_back_instructions": (
            "枠に裏向きのカードを合わせ、「裏面確定」を押してください。枠内の画像を取得します。"
        ),
        "guided_ready": "登録完了",
        "guided_ready_instructions": (
            "カードと裏面を登録し、自動認識を開始しました。カメ"
            "ラを動かした場合は再接続して登録し直してください。"
        ),
        "guided_index": (
            "カード画像を準備しています。表向きのカードを中央の枠内に置いてお待ちください。"
        ),
        "guided_size_pending": "カードサイズ：登録待ち",
        "guided_back_pending": "裏面：登録待ち（必須）",
        "guided_back_registered": "裏面：登録済み（{mode}）",
        "guided_required": ("カード・裏面の登録が完了すると、自動認識を開始します。"),
        "size_selected": "設定サイズ：短辺 {short:.0f} × 長辺 {long:.0f} px",
        "back_patterned": "模様あり",
        "back_solid": "無地",
        "card_zones": "カードゾーンを表示",
        "zone_concerto": "協奏エリア",
        "zone_character_deck": "キャラデッキ",
        "zone_action": "アクションエリア",
        "zone_leader": "リーダーエリア",
        "zone_back": "バックエリア",
        "zone_trash": "トラッシュ",
        "zone_action_deck": "アクションデッキ",
        "back_unset": "裏面：登録待ち（必須）",
        "back_registered": "裏面登録済み。プレビューを確認し、表返しの検出を試せます。",
        "auto_baseline": "背景を取り直す",
        "auto_manual": "手動認識",
        "auto_test": "差分テスト（照合なし）",
        "auto_recognize": "自動認識",
        "auto_ready": (
            "サイズ {short:.0f} × {long:.0f} px。置く場所を静止させてからカードを置いてください。"
        ),
        "auto_moving": "動きを検出中… 候補ごとに周辺の静止を確認します。",
        "auto_settling": "候補周辺の静止を確認中…",
        "auto_watching": "監視中。カードを置くと、変化した場所に橙色の点線枠を表示します。",
        "auto_paused": "自動検出は停止中です。差分テストまたは自動認識を選ぶと再開します。",
        "auto_changed": "変化を検出: {count}領域・映像の{ratio:.1f}%（橙色の点線枠）",
        "auto_checking": "変化した領域のカードを確認中…",
        "auto_confirmed": "複数時点でカードを確認し、情報を更新しました。",
        "auto_multiple": "{count}枚を検出しました。認識候補から表示するカードを選んでください。",
        "auto_uncertain": (
            "カードを確定できませんでした。反射や遮蔽を除き、カードを置き直してください。"
        ),
        "auto_recalibrate": (
            "解像度または盤面の大幅な変化を検出しました。サイズを再設定してください。"
        ),
        "window_title": "鳴潮：対決 カードアシスタント",
        "settings": "設定",
        "recognition_outline_color": "認識枠の色…",
        "recognition_outline_color_title": "認識枠の色",
        "language": "言語",
        "input": "入力:",
        "recognition_candidates": "認識候補:",
        "no_candidates": "認識候補なし",
        "recognition_result": "認識結果",
        "no_recognition_result": "認識結果なし",
        "camera_prompt": "カメラを開始してください",
        "camera_start": "カメラ開始",
        "camera_stop": "カメラ停止",
        "preparing_images": "カード画像を準備しています…",
        "preparing_progress": "カード画像を準備しています… {current}/{total}",
        "ready": "準備完了（画像 {count}件）。カメラ映像内のカードをクリックしてください。",
        "index_failed": "カード画像の準備に失敗しました: {message}",
        "no_camera": "Windows上で利用可能なカメラが見つかりません。",
        "connecting_camera": "{device} に接続しています…",
        "camera_stopped": "カメラを停止しました。",
        "camera_in_use": "{device} を使用中",
        "selected_camera_missing": "選択したカメラがWindows上で見つかりません。",
        "camera_start_failed": "カメラの開始に失敗しました。",
        "camera_error": "カメラの開始に失敗しました: {message}",
        "wait_for_images": "カード画像の準備が終わるまでお待ちください。",
        "start_camera_first": "先にカメラを開始してください。",
        "recognizing_region": "選択範囲のカードを認識しています…",
        "recognizing_click": "クリック位置のカードを認識しています…",
        "not_recognized": (
            "カードを認識できませんでした。見えている絵柄部分をクリックしてください。"
        ),
        "check_candidates": "（候補を確認してください）",
        "recognition_complete": "認識完了{guidance}・処理時間 {elapsed:.0f} ms",
        "recognition_failed": "認識処理に失敗しました: {message}",
        "life_title": "自分のライフ",
        "hide_life": "ライフカウンターを隠す",
        "decrease_life": "ライフを1減らす",
        "increase_life": "ライフを1増やす",
        "reset": "リセット",
        "show_life": "ライフカウンターを表示",
        "turn_management": "ターン管理",
        "action_used": "使用済み",
        "action_unused": "未使用",
        "level_up": "レベルアップ",
        "switch": "切り替え",
        "charge": "チャージ",
        "reset_turn_actions": "ターン終了時に使用権をリセット",
        "reset_turn_actions_tip": "ターン終了：使用権をすべて戻す",
        "mark_used": "{action}を使用済みにする",
        "mark_unused": "{action}を未使用に戻す",
        "battle_status": "戦況",
        "p1_advantage": "PLAYER 1が優勢",
        "battle_even": "戦況は互角",
        "p2_advantage": "PLAYER 2が優勢",
        "p1_advantage_short": "P1 優勢",
        "even_short": "互角",
        "p2_advantage_short": "P2 優勢",
    },
    Language.EN: {
        "guided_back_confirm": "Confirm card back",
        "guided_back_capture_error": (
            "Capture failed. Check that the complete card is inside the frame and confirm again."
        ),
        "guided_wait_camera": "Start the camera to register your card",
        "guided_wait_camera_instructions": (
            "Register a card first, then align its back with the frame and confirm capture."
        ),
        "guided_front": "1 / 2  Register card",
        "guided_front_instructions": (
            "Place one face-up card inside the central dashed guide and "
            "remove your hands. Setup advances after stable recognition."
        ),
        "guided_back": "2 / 2  Register card back",
        "guided_back_instructions": (
            "Align the face-down card with the fixed frame, then press Confirm card back "
            "to capture the image inside it."
        ),
        "guided_ready": "Registration complete",
        "guided_ready_instructions": (
            "Your card and back are registered. Automatic recognition has "
            "started. Reconnect the camera and register again if you move it."
        ),
        "guided_index": (
            "Preparing card images. Place one face-up card inside the central guide and wait."
        ),
        "guided_size_pending": "Card size: waiting for registration",
        "guided_back_pending": ("Card back: waiting for registration (required)"),
        "guided_back_registered": "Card back: registered ({mode})",
        "guided_required": (
            "Automatic recognition starts after both the card and its back are registered."
        ),
        "size_selected": ("Card size: short edge {short:.0f} × long edge {long:.0f} px"),
        "back_patterned": "Patterned",
        "back_solid": "Solid color",
        "card_zones": "Show card zones",
        "zone_concerto": "Concerto Area",
        "zone_character_deck": "Character Deck",
        "zone_action": "Action Area",
        "zone_leader": "Leader Area",
        "zone_back": "Back Area",
        "zone_trash": "Trash",
        "zone_action_deck": "Action Deck",
        "back_unset": "Card back: waiting for registration (required)",
        "back_registered": (
            "Card back registered. Check the preview, then test turning a card face up."
        ),
        "auto_baseline": "Reset background",
        "auto_manual": "Manual recognition",
        "auto_test": "Difference test (no matching)",
        "auto_recognize": "Automatic recognition",
        "auto_ready": (
            "Size {short:.0f} × {long:.0f} px. Let the card area settle, then place a card."
        ),
        "auto_moving": "Motion detected. Checking each candidate's surroundings independently…",
        "auto_settling": "Checking stillness around candidates…",
        "auto_watching": "Watching. Place a card to see orange dashed change boxes.",
        "auto_paused": (
            "Detection paused. Select difference test or automatic recognition to resume."
        ),
        "auto_changed": "Change: {count} regions, {ratio:.1f}% of the view (orange dashed boxes)",
        "auto_checking": "Checking cards in the changed area…",
        "auto_confirmed": "Card confirmed across separate frames. Information updated.",
        "auto_multiple": "Found {count} cards. Select one from the candidates.",
        "auto_uncertain": "Card uncertain. Remove glare or obstruction, then place it again.",
        "auto_recalibrate": "Resolution or a large scene change detected. Calibrate again.",
        "window_title": "Wuthering Waves: Versus Card Assistant",
        "settings": "Settings",
        "recognition_outline_color": "Recognition outline color…",
        "recognition_outline_color_title": "Recognition Outline Color",
        "language": "Language",
        "input": "Input:",
        "recognition_candidates": "Candidates:",
        "no_candidates": "No candidates",
        "recognition_result": "Recognition result",
        "no_recognition_result": "No recognition result",
        "camera_prompt": "Start the camera",
        "camera_start": "Start Camera",
        "camera_stop": "Stop Camera",
        "preparing_images": "Preparing card images…",
        "preparing_progress": "Preparing card images… {current}/{total}",
        "ready": "Ready ({count} images). Click a card in the camera view.",
        "index_failed": "Failed to prepare card images: {message}",
        "no_camera": "No camera is available in Windows.",
        "connecting_camera": "Connecting to {device}…",
        "camera_stopped": "Camera stopped.",
        "camera_in_use": "Using {device}",
        "selected_camera_missing": "The selected camera was not found in Windows.",
        "camera_start_failed": "Failed to start the camera.",
        "camera_error": "Failed to start the camera: {message}",
        "wait_for_images": "Wait until the card images are ready.",
        "start_camera_first": "Start the camera first.",
        "recognizing_region": "Recognizing the card in the selected area…",
        "recognizing_click": "Recognizing the card at the clicked position…",
        "not_recognized": "Card not recognized. Click a visible part of its artwork.",
        "check_candidates": " (check the candidates)",
        "recognition_complete": "Recognition complete{guidance} · {elapsed:.0f} ms",
        "recognition_failed": "Recognition failed: {message}",
        "life_title": "Your Life",
        "hide_life": "Hide the life counter",
        "decrease_life": "Decrease Life by 1",
        "increase_life": "Increase Life by 1",
        "reset": "Reset",
        "show_life": "Show Life Counter",
        "turn_management": "Turn Actions",
        "action_used": "Used",
        "action_unused": "Unused",
        "level_up": "Level Up",
        "switch": "Switch",
        "charge": "Charge",
        "reset_turn_actions": "Reset turn actions",
        "reset_turn_actions_tip": "End turn: reset all turn actions",
        "mark_used": "Mark {action} as used",
        "mark_unused": "Mark {action} as unused",
        "battle_status": "Battle Status",
        "p1_advantage": "PLAYER 1 is ahead",
        "battle_even": "Battle is even",
        "p2_advantage": "PLAYER 2 is ahead",
        "p1_advantage_short": "P1 Ahead",
        "even_short": "Even",
        "p2_advantage_short": "P2 Ahead",
    },
    Language.ZH_CN: {
        "guided_back_confirm": "确认卡背",
        "guided_back_capture_error": ("获取失败。请确认完整卡牌位于框内，然后再次点击“确认卡背”。"),
        "guided_wait_camera": "请启动摄像头，开始登记",
        "guided_wait_camera_instructions": (
            "摄像头启动后，先自动登记卡牌，再对齐固定框确认获取卡背。"
        ),
        "guided_front": "1 / 2　登记卡牌",
        "guided_front_instructions": (
            "请将一张正面卡牌放在中央虚线框内，并移开双手。稳定识别后将自动进入下一步。"
        ),
        "guided_back": "2 / 2　登记卡背",
        "guided_back_instructions": (
            "请将背面朝上的卡牌对齐固定框，然后点击“确认卡背”，获取框内图像。"
        ),
        "guided_ready": "登记完成",
        "guided_ready_instructions": (
            "已登记卡牌和卡背，自动识别已启动。如移动摄像头，请重新连接并登记。"
        ),
        "guided_index": ("正在准备卡牌图像。请将正面卡牌放在中央框内并等待。"),
        "guided_size_pending": "卡牌尺寸：等待登记",
        "guided_back_pending": "卡背：等待登记（必需）",
        "guided_back_registered": "卡背：已登记（{mode}）",
        "guided_required": "卡牌和卡背全部登记完成后，将自动启动识别。",
        "size_selected": "卡牌尺寸：短边 {short:.0f} × 长边 {long:.0f} px",
        "back_patterned": "有图案",
        "back_solid": "纯色",
        "card_zones": "显示卡牌区域",
        "zone_concerto": "协奏区",
        "zone_character_deck": "角色牌组",
        "zone_action": "行动区",
        "zone_leader": "领袖区",
        "zone_back": "后场区",
        "zone_trash": "弃牌区",
        "zone_action_deck": "行动牌组",
        "back_unset": "卡背：等待登记（必需）",
        "back_registered": "卡背已登记。请确认预览，然后测试将卡牌翻至正面。",
        "auto_baseline": "重新获取背景",
        "auto_manual": "手动识别",
        "auto_test": "差分测试（不匹配）",
        "auto_recognize": "自动识别",
        "auto_ready": "尺寸 {short:.0f} × {long:.0f} px。等待放置区域静止后放置卡牌。",
        "auto_moving": "检测到移动，正在分别确认候选区域周围是否静止…",
        "auto_settling": "正在确认候选区域周围静止…",
        "auto_watching": "正在监控。放置卡牌后，变化区域将显示橙色虚线框。",
        "auto_paused": "检测已暂停。请选择差分测试或自动识别以继续。",
        "auto_changed": "检测到变化：{count}个区域，占画面{ratio:.1f}%（橙色虚线框）",
        "auto_checking": "正在确认变化区域中的卡牌…",
        "auto_confirmed": "已通过不同时刻的画面确认卡牌并更新信息。",
        "auto_multiple": "检测到{count}张卡牌。请从候选项中选择。",
        "auto_uncertain": "无法确认卡牌。请消除反光或遮挡后重新放置。",
        "auto_recalibrate": "检测到分辨率或场景大幅变化。请重新设置尺寸。",
        "window_title": "鸣潮：对决 卡牌助手",
        "settings": "设置",
        "recognition_outline_color": "识别框颜色…",
        "recognition_outline_color_title": "识别框颜色",
        "language": "语言",
        "input": "输入：",
        "recognition_candidates": "识别候选：",
        "no_candidates": "无识别候选",
        "recognition_result": "识别结果",
        "no_recognition_result": "无识别结果",
        "camera_prompt": "请启动摄像头",
        "camera_start": "启动摄像头",
        "camera_stop": "停止摄像头",
        "preparing_images": "正在准备卡牌图片…",
        "preparing_progress": "正在准备卡牌图片… {current}/{total}",
        "ready": "准备完成（{count}张图片）。请点击摄像画面中的卡牌。",
        "index_failed": "卡牌图片准备失败：{message}",
        "no_camera": "Windows中没有可用的摄像头。",
        "connecting_camera": "正在连接{device}…",
        "camera_stopped": "摄像头已停止。",
        "camera_in_use": "正在使用{device}",
        "selected_camera_missing": "Windows中找不到所选摄像头。",
        "camera_start_failed": "摄像头启动失败。",
        "camera_error": "摄像头启动失败：{message}",
        "wait_for_images": "请等待卡牌图片准备完成。",
        "start_camera_first": "请先启动摄像头。",
        "recognizing_region": "正在识别选定区域中的卡牌…",
        "recognizing_click": "正在识别点击位置的卡牌…",
        "not_recognized": "无法识别卡牌。请点击清晰可见的卡图区域。",
        "check_candidates": "（请确认候选）",
        "recognition_complete": "识别完成{guidance}・处理时间 {elapsed:.0f} ms",
        "recognition_failed": "识别失败：{message}",
        "life_title": "己方生命值",
        "hide_life": "隐藏生命值计数器",
        "decrease_life": "生命值减1",
        "increase_life": "生命值加1",
        "reset": "重置",
        "show_life": "显示生命值计数器",
        "turn_management": "回合管理",
        "action_used": "已使用",
        "action_unused": "未使用",
        "level_up": "升级",
        "switch": "切换",
        "charge": "充能",
        "reset_turn_actions": "重置本回合行动",
        "reset_turn_actions_tip": "回合结束：重置所有行动",
        "mark_used": "将{action}标记为已使用",
        "mark_unused": "将{action}恢复为未使用",
        "battle_status": "战况",
        "p1_advantage": "PLAYER 1占优",
        "battle_even": "战况均势",
        "p2_advantage": "PLAYER 2占优",
        "p1_advantage_short": "P1 优势",
        "even_short": "均势",
        "p2_advantage_short": "P2 优势",
    },
}


def tr(language: Language, key: str, **values: Any) -> str:
    return TRANSLATIONS[language][key].format(**values)
