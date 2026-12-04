import math
import sys
from pathlib import Path

import pygame

# Resolve project root (<root>/src/gui/game.py -> <root>)
ROOT_DIR = Path(__file__).resolve().parents[2]
ASSET_DIR = ROOT_DIR / "asset"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.ai.agent import XiangqiAgent, is_valid_gui_move
from src.ai.board import INITIAL_BOARD_STATE

# Constants
SQ_WIDTH = 50
UI_WIDTH = 250
BOARD_WIDTH = SQ_WIDTH * 10 + 9
BOARD_HEIGHT = SQ_WIDTH * 11 + 10

ROW = ["J", "I", "H", "G", "F", "E", "D", "C", "B", "A"]
COL = ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
POS_TBL = {}
for r in range(10):
    for c in range(9):
        POS_TBL[ROW[r] + COL[c]] = (SQ_WIDTH * (c + 1) + c, SQ_WIDTH * (r + 1) + r)
P_BTN = (BOARD_WIDTH + UI_WIDTH // 2 - SQ_WIDTH // 2, SQ_WIDTH * 4.5, SQ_WIDTH, SQ_WIDTH)
R_BTN = (BOARD_WIDTH + UI_WIDTH // 2 - SQ_WIDTH // 2, SQ_WIDTH * 7, SQ_WIDTH, SQ_WIDTH)
S_BTN = (BOARD_WIDTH + UI_WIDTH // 2 - SQ_WIDTH // 2, SQ_WIDTH * 9.5, SQ_WIDTH, SQ_WIDTH)

# AI Agent
ai = XiangqiAgent(max_depth=64, time_limit=15.0)

# States
GAME_STATE = {
    "turn": "R",    # Which color's turn (Red moves first in Xiangqi)
    "side": "B",    # Flipped to "R" on launch by swap_sides() below
    "player": "R",  # Player starts as Red (moves first)
}

BOARD_STATE = dict(INITIAL_BOARD_STATE)

MOUSE_STATE = ""  # empty string: IDLE, non-empty string: SELECT
game_over = False

# Colors
CLR_GameBg = (255, 255, 255)
CLR_BoardBg = (206, 92, 0)
CLR_BoardSq = (252, 175, 62)
CLR_Piece = (250, 214, 160)
CLR_Outline = (0, 0, 0)

# Pygame Setup
pygame.init()
font = pygame.font.Font(None, SQ_WIDTH)
screen = pygame.display.set_mode((SQ_WIDTH * 10 + 9 + UI_WIDTH, SQ_WIDTH * 11 + 10))
clock = pygame.time.Clock()
running = True

# Load Piece Assets
RG_PNG = pygame.image.load(str(ASSET_DIR / "R_General.png")).convert_alpha()
RA_PNG = pygame.image.load(str(ASSET_DIR / "R_Advisor.png")).convert_alpha()
RE_PNG = pygame.image.load(str(ASSET_DIR / "R_Elephant.png")).convert_alpha()
RH_PNG = pygame.image.load(str(ASSET_DIR / "R_Horse.png")).convert_alpha()
RR_PNG = pygame.image.load(str(ASSET_DIR / "R_Chariot.png")).convert_alpha()
RC_PNG = pygame.image.load(str(ASSET_DIR / "R_Cannon.png")).convert_alpha()
RS_PNG = pygame.image.load(str(ASSET_DIR / "R_Soldier.png")).convert_alpha()

BG_PNG = pygame.image.load(str(ASSET_DIR / "B_General.png")).convert_alpha()
BA_PNG = pygame.image.load(str(ASSET_DIR / "B_Advisor.png")).convert_alpha()
BE_PNG = pygame.image.load(str(ASSET_DIR / "B_Elephant.png")).convert_alpha()
BH_PNG = pygame.image.load(str(ASSET_DIR / "B_Horse.png")).convert_alpha()
BR_PNG = pygame.image.load(str(ASSET_DIR / "B_Chariot.png")).convert_alpha()
BC_PNG = pygame.image.load(str(ASSET_DIR / "B_Cannon.png")).convert_alpha()
BS_PNG = pygame.image.load(str(ASSET_DIR / "B_Soldier.png")).convert_alpha()

# Load Button Icons (pre-scaled to fit inside button border)
btn_icon_size = (SQ_WIDTH - 2, SQ_WIDTH - 2)
B_ICON_PNG = pygame.transform.smoothscale(
    pygame.image.load(str(ASSET_DIR / "B_Icon.png")).convert_alpha(), btn_icon_size
)
R_ICON_PNG = pygame.transform.smoothscale(
    pygame.image.load(str(ASSET_DIR / "R_Icon.png")).convert_alpha(), btn_icon_size
)
RESET_ICON_PNG = pygame.transform.smoothscale(
    pygame.image.load(str(ASSET_DIR / "Reset_Icon.png")).convert_alpha(), btn_icon_size
)
FLIP_ICON_PNG = pygame.transform.smoothscale(
    pygame.image.load(str(ASSET_DIR / "Flip_Icon.png")).convert_alpha(), btn_icon_size
)

piece_width = int(SQ_WIDTH * 0.8) if int(SQ_WIDTH * 0.8) % 2 == 1 else int(SQ_WIDTH * 0.8) + 1


# Renders board background
def render_board():
    # Board Background
    pygame.draw.rect(screen, CLR_BoardBg, (0, 0, SQ_WIDTH * 10 + 9, SQ_WIDTH * 11 + 10))

    # Board Outline
    pygame.draw.rect(screen, CLR_Outline, (SQ_WIDTH, SQ_WIDTH, SQ_WIDTH * 8 + 9, SQ_WIDTH * 9 + 10))

    if GAME_STATE["side"] == "B":
        # Black Grid and River
        for r in ["J", "I", "H", "G", "E", "D", "C", "B"]:
            for c in ["1", "2", "3", "4", "5", "6", "7", "8"]:
                pos = POS_TBL[r + c]
                pygame.draw.rect(screen, CLR_BoardSq, (pos[0] + 1, pos[1] + 1, SQ_WIDTH, SQ_WIDTH))
        pygame.draw.rect(screen, CLR_BoardSq, (POS_TBL["F1"][0] + 1, POS_TBL["F1"][1] + 1, SQ_WIDTH * 8 + 7, SQ_WIDTH))
    else:
        # Red Grid and River
        for r in ["A", "B", "C", "D", "F", "G", "H", "I"]:
            for c in ["9", "8", "7", "6", "5", "4", "3", "2"]:
                pos = POS_TBL[r + c]
                pygame.draw.rect(screen, CLR_BoardSq, (pos[0] + 1, pos[1] + 1, SQ_WIDTH, SQ_WIDTH))
        pygame.draw.rect(screen, CLR_BoardSq, (POS_TBL["E9"][0] + 1, POS_TBL["E9"][1] + 1, SQ_WIDTH * 8 + 7, SQ_WIDTH))

    # Palace
    for pos in [
        [POS_TBL["J4"], POS_TBL["H6"]],
        [POS_TBL["J6"], POS_TBL["H4"]],
        [POS_TBL["C4"], POS_TBL["A6"]],
        [POS_TBL["C6"], POS_TBL["A4"]],
    ]:
        pygame.draw.line(screen, CLR_Outline, pos[0], pos[1], width=1)

    # Marks
    for pos in [
        POS_TBL["H2"], POS_TBL["H8"], POS_TBL["G1"], POS_TBL["G3"], POS_TBL["G5"], POS_TBL["G7"], POS_TBL["G9"],
        POS_TBL["C2"], POS_TBL["C8"], POS_TBL["D1"], POS_TBL["D3"], POS_TBL["D5"], POS_TBL["D7"], POS_TBL["D9"],
    ]:
        x = SQ_WIDTH // 5
        y = SQ_WIDTH // 15
        if pos[0] > SQ_WIDTH:
            pygame.draw.line(screen, CLR_Outline, (pos[0] - x, pos[1] - y), (pos[0] - y, pos[1] - y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] - y, pos[1] - x), (pos[0] - y, pos[1] - y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] - x, pos[1] + y), (pos[0] - y, pos[1] + y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] - y, pos[1] + x), (pos[0] - y, pos[1] + y), width=1)
        if pos[0] < SQ_WIDTH * 9 + 8:
            pygame.draw.line(screen, CLR_Outline, (pos[0] + x, pos[1] - y), (pos[0] + y, pos[1] - y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] + y, pos[1] - x), (pos[0] + y, pos[1] - y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] + x, pos[1] + y), (pos[0] + y, pos[1] + y), width=1)
            pygame.draw.line(screen, CLR_Outline, (pos[0] + y, pos[1] + x), (pos[0] + y, pos[1] + y), width=1)


def render_ui():
    def render_text(text, loc):
        text_surface = font.render(text, True, "Black")
        text_rect = text_surface.get_rect()
        text_rect.center = (loc[0], loc[1])
        screen.blit(text_surface, text_rect)

    pygame.draw.rect(screen, CLR_BoardSq, (BOARD_WIDTH, 0, UI_WIDTH, BOARD_HEIGHT))
    pygame.draw.line(screen, CLR_Outline, (BOARD_WIDTH, 0), (BOARD_WIDTH, BOARD_HEIGHT), width=1)

    render_text("Player Side", (BOARD_WIDTH + UI_WIDTH // 2, SQ_WIDTH * 4))
    pygame.draw.rect(screen, CLR_Outline, P_BTN)
    pygame.draw.rect(screen, CLR_Piece, (P_BTN[0] + 1, P_BTN[1] + 1, P_BTN[2] - 2, P_BTN[3] - 2))
    player_icon = R_ICON_PNG if GAME_STATE["player"] == "R" else B_ICON_PNG
    screen.blit(player_icon, (P_BTN[0] + 1, P_BTN[1] + 1))

    render_text("Reset Game", (BOARD_WIDTH + UI_WIDTH // 2, SQ_WIDTH * 6.5))
    pygame.draw.rect(screen, CLR_Outline, R_BTN)
    pygame.draw.rect(screen, CLR_Piece, (R_BTN[0] + 1, R_BTN[1] + 1, R_BTN[2] - 2, R_BTN[3] - 2))
    screen.blit(RESET_ICON_PNG, (R_BTN[0] + 1, R_BTN[1] + 1))

    render_text("Flip Board", (BOARD_WIDTH + UI_WIDTH // 2, SQ_WIDTH * 9))
    pygame.draw.rect(screen, CLR_Outline, S_BTN)
    pygame.draw.rect(screen, CLR_Piece, (S_BTN[0] + 1, S_BTN[1] + 1, S_BTN[2] - 2, S_BTN[3] - 2))
    screen.blit(FLIP_ICON_PNG, (S_BTN[0] + 1, S_BTN[1] + 1))


# Renders all pieces based on board state
def render_pieces():
    for piece in BOARD_STATE:
        pos_key = BOARD_STATE[piece]
        if pos_key != "":
            pos = POS_TBL[pos_key]
            if piece == MOUSE_STATE:
                pygame.draw.ellipse(
                    screen,
                    CLR_Outline,
                    (pos[0] - piece_width // 2 - 1, pos[1] - piece_width // 2 - 1, piece_width + 2, piece_width + 2),
                )
            pygame.draw.ellipse(
                screen,
                CLR_Outline,
                (pos[0] - piece_width // 2, pos[1] - piece_width // 2, piece_width, piece_width),
            )
            screen.blit(
                pygame.transform.smoothscale(globals()[piece[0:2] + "_PNG"], (piece_width - 2, piece_width - 2)),
                (pos[0] - piece_width // 2 + 1, pos[1] - piece_width // 2 + 1),
            )


def move_piece(piece, pos):
    for p in BOARD_STATE:
        if p != piece and BOARD_STATE[p] == pos:
            BOARD_STATE[p] = ""
            break
    BOARD_STATE[piece] = pos


def swap_sides():
    if GAME_STATE["side"] == "B":
        for r in range(10):
            for c in range(9):
                POS_TBL[ROW[r] + COL[c]] = (SQ_WIDTH * (9 - c) + 8 - c, SQ_WIDTH * (10 - r) + 9 - r)
        GAME_STATE["side"] = "R"
    else:
        for r in range(10):
            for c in range(9):
                POS_TBL[ROW[r] + COL[c]] = (SQ_WIDTH * (c + 1) + c, SQ_WIDTH * (r + 1) + r)
        GAME_STATE["side"] = "B"


def reset_game():
    global MOUSE_STATE, game_over
    BOARD_STATE.clear()
    BOARD_STATE.update(INITIAL_BOARD_STATE)
    GAME_STATE["turn"] = "R"
    MOUSE_STATE = ""
    game_over = False
    ai.reset()


# Start with Red at the bottom to match the player's starting side
swap_sides()

while running:
    # Get events
    for event in pygame.event.get():
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mouse_x, mouse_y = event.pos
            if P_BTN[0] <= mouse_x <= P_BTN[0] + P_BTN[2] and P_BTN[1] <= mouse_y <= P_BTN[1] + P_BTN[3]:
                GAME_STATE["player"] = "R" if GAME_STATE["player"] == "B" else "B"
                if GAME_STATE["side"] != GAME_STATE["player"]:
                    swap_sides()
                reset_game()
            elif R_BTN[0] <= mouse_x <= R_BTN[0] + R_BTN[2] and R_BTN[1] <= mouse_y <= R_BTN[1] + R_BTN[3]:
                reset_game()
            elif S_BTN[0] <= mouse_x <= S_BTN[0] + S_BTN[2] and S_BTN[1] <= mouse_y <= S_BTN[1] + S_BTN[3]:
                swap_sides()
            elif not game_over and GAME_STATE["turn"] == GAME_STATE["player"]:
                if MOUSE_STATE == "":
                    for p in BOARD_STATE:
                        if BOARD_STATE[p] != "" and p[0] == GAME_STATE["player"]:
                            pos = POS_TBL[BOARD_STATE[p]]
                            if math.hypot(mouse_x - pos[0], mouse_y - pos[1]) <= piece_width // 2:
                                MOUSE_STATE = p
                                break
                else:
                    for pos_name in POS_TBL:
                        pos = POS_TBL[pos_name]
                        if math.hypot(mouse_x - pos[0], mouse_y - pos[1]) <= piece_width // 2:
                            if is_valid_gui_move(BOARD_STATE, MOUSE_STATE, pos_name):
                                move_piece(MOUSE_STATE, pos_name)
                                GAME_STATE["turn"] = "R" if GAME_STATE["turn"] == "B" else "B"
                            break
                    MOUSE_STATE = ""

        if event.type == pygame.QUIT:
            running = False

    # Render screen
    screen.fill(CLR_GameBg)
    render_board()
    render_ui()
    render_pieces()

    # Refresh screen before AI thinks
    pygame.display.flip()

    # AI turn
    if not game_over and GAME_STATE["turn"] != GAME_STATE["player"]:
        ai_move = ai.select_gui_move(BOARD_STATE, side_to_move=GAME_STATE["turn"])
        if ai_move is not None:
            piece, target_pos = ai_move
            move_piece(piece, target_pos)
            GAME_STATE["turn"] = GAME_STATE["player"]
        else:
            print("Game Over! You win.")
            game_over = True

    clock.tick(60)

pygame.quit()
