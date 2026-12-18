#include "drawing.h"
.intel_syntax noprefix
.section .text
.global start, start_end, window_proc, window_proc_end, fatal, fatal_end
.global gdi_rect, gdi_rect_end, windows_draw_call, windows_toggle_call

start:
    sub rsp, 184
    pxor xmm0, xmm0
    movdqu [rsp+96], xmm0
    movdqu [rsp+112], xmm0
    movdqu [rsp+128], xmm0
    movdqu [rsp+144], xmm0
    movdqu [rsp+160], xmm0
    xor ecx, ecx
    call [rip+GetModuleHandleA]
    mov [rsp+120], rax
    mov rax, [rip+callback_address]
    mov [rsp+104], rax
    mov qword ptr [rsp+144], 6
    lea rax, [rip+class_name]
    mov [rsp+160], rax
    lea rcx, [rsp+96]
    call [rip+RegisterClassA]
    test ax, ax
    jz fatal_call
    xor ecx, ecx
    lea rdx, [rip+class_name]
    lea r8, [rip+title]
    mov r9d, 0x10ca0000
    mov dword ptr [rsp+32], 0x80000000
    mov dword ptr [rsp+40], 0x80000000
    mov dword ptr [rsp+48], 224
    mov dword ptr [rsp+56], 232
    xor eax, eax
    mov [rsp+64], rax
    mov [rsp+72], rax
    mov rax, [rsp+120]
    mov [rsp+80], rax
    mov qword ptr [rsp+88], 0
    call [rip+CreateWindowExA]
    test rax, rax
    jz fatal_call
message_loop:
    lea rcx, [rsp+96]
    xor edx, edx
    xor r8d, r8d
    xor r9d, r9d
    call [rip+GetMessageA]
    test eax, eax
    js fatal_call
    jz finished
    lea rcx, [rsp+96]
    call [rip+DispatchMessageA]
    jmp message_loop
finished:
    xor ecx, ecx
    call [rip+ExitProcess]
fatal_call:
    call fatal
start_end:

window_proc:
    sub rsp, 168
    mov [rsp+32], rcx
    cmp edx, 15
    je paint
    cmp edx, 0x201
    je click
    cmp edx, 2
    je destroyed
    call [rip+DefWindowProcA]
    jmp return_window
click:
    mov eax, [rip+state]
windows_toggle_call:
    call toggle
    mov [rip+state], eax
    mov rcx, [rsp+32]
    xor edx, edx
    mov r8d, 1
    call [rip+InvalidateRect]
    test eax, eax
    jz paint_failed
    jmp handled
destroyed:
    xor ecx, ecx
    call [rip+PostQuitMessage]
    jmp handled
paint:
    lea rdx, [rsp+72]
    call [rip+BeginPaint]
    test rax, rax
    jz paint_failed
    mov [rsp+40], rax
    mov ecx, 18
    call [rip+GetStockObject]
    test rax, rax
    jz paint_failed
    mov [rsp+48], rax
    lea rcx, [rip+gdi_rect]
    imul edx, [rip+state], NARROW
    lea r8, [rip+scene_end]
    lea r9, [rsp+40]
windows_draw_call:
    call draw_core
    mov rcx, [rsp+32]
    lea rdx, [rsp+72]
    call [rip+EndPaint]
    jmp handled
paint_failed:
    call fatal
handled:
    xor eax, eax
return_window:
    add rsp, 168
    ret
window_proc_end:

gdi_rect:
    sub rsp, 56
    mov [rsp+32], rcx
    mov [rsp+40], r8
    test edx, edx
    js fill_rect
    mov rcx, [rcx]
    // Convert RGB to a Win32 COLORREF.
    bswap edx
    shr edx, 8
    call [rip+SetDCBrushColor]
    cmp eax, -1
    je rect_failed
fill_rect:
    mov rax, [rsp+32]
    mov rcx, [rax]
    mov r8, [rax+8]
    mov rdx, [rsp+40]
    call [rip+FillRect]
    test eax, eax
    jz rect_failed
    add rsp, 56
    ret
rect_failed:
    call fatal
gdi_rect_end:

fatal:
    sub rsp, 40
    xor ecx, ecx
    lea rdx, [rip+error_message]
    lea r8, [rip+title]
    mov r9d, 16
    call [rip+MessageBoxA]
    mov ecx, 1
    call [rip+ExitProcess]
    ud2
fatal_end:

class_name: .asciz "Penguin"
title: .asciz "Windows - click the panes"
error_message: .asciz "Window or drawing failed."
.section .note.GNU-stack,"",@progbits
