#include "drawing.h"
.intel_syntax noprefix
.section .text
.global draw_core, draw_core_end, toggle, palette, panes, penguin, scene_end

// RCX = rectangle callback, EDX = active motion, R8 = exclusive end, R9 = context.
// Only volatile registers common to both ABIs; reserve Windows shadow space.
draw_core:
    sub rsp, 88
    mov [rsp+32], rcx
    mov [rsp+40], r9
    mov [rsp+48], edx
    mov [rsp+80], r8
    lea r10, [rip+penguin]
next:
    movsx edx, byte ptr [r10]
    movsx eax, byte ptr [r10+1]
    add eax, DRAW_ORIGIN
    movzx ecx, byte ptr [r10+2]
    movzx r8d, byte ptr [r10+3]
    movzx r9d, byte ptr [r10+4]
    test [rsp+48], dl
    je bounds
    test dl, LIFT
    jz open_pane
    sub ecx, WAVE_DISTANCE
    jmp bounds
open_pane:
    sub r8d, OPEN_DISTANCE
    test dl, RIGHT_PANE
    jz bounds
    add eax, OPEN_DISTANCE
bounds:
    mov [rsp+64], eax
    mov [rsp+68], ecx
    add eax, r8d
    add ecx, r9d
    mov [rsp+72], eax
    mov [rsp+76], ecx
    add r10, 5
    mov [rsp+56], r10
    // A negative EDX tells the callback to keep its current brush color.
    test edx, edx
    js fill
    and edx, 15
    lea r11, [rip+palette]
    mov edx, [r11+rdx*4]
fill:
    mov rcx, [rsp+40]
    lea r8, [rsp+64]
    call [rsp+32]
    mov r10, [rsp+56]
    cmp r10, [rsp+80]
    jb next
    add rsp, 88
    ret
draw_core_end:
toggle:
    xor eax, 1
    ret

palette:
    .long 0xffffff, 0x0078e8, 0xf5f5f5, 0x181818, 0xffae22

// Both adapters replay the same prefix, starting with a fresh brush each frame.
.set last_color, -1
.macro rect color, x, y, width, height, motion=0
    .if \color == last_color
        .byte (\color | \motion | REUSE_COLOR)
    .else
        .byte (\color | \motion)
    .endif
    .set last_color, \color
    .byte (\x - 16), \y, \width, \height
.endm
penguin:
    rect 2,   0,   0, 208, 193
    rect 3,  60,  48,  80,  96
    rect 3,  68,  16,  64,  56
    rect 0,  76,  72,  48,  56
    rect 0,  84,  32,   8,  12
    rect 0, 108,  32,   8,  12
    rect 4,  92,  48,  16,  12
    rect 4,  60, 144,  32,  12
    rect 4, 108, 144,  32,  12
    rect 3,  44,  80,  16,  48, LIFT
    rect 3, 140,  80,  16,  48, LIFT
panes:
    rect 1,  24,  16,  56,  64, NARROW
    rect 1, 120,  16,  56,  64, (NARROW | RIGHT_PANE)
    rect 1,  24,  96,  56,  64, NARROW
    rect 1, 120,  96,  56,  64, (NARROW | RIGHT_PANE)
scene_end:
.section .note.GNU-stack,"",@progbits
