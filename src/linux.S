#include "drawing.h"
.intel_syntax noprefix
.section .text
.global linux_start, linux_draw_call, linux_toggle_call

.macro xcall number
    call [rip+functions+8*\number]
.endm

linux_start:
    xor ebp, ebp
    mov r9, rdx
    pop rsi
    mov rdx, rsp
    and rsp, -16
    push rax
    push rsp
    xor r8d, r8d
    xor ecx, ecx
    lea rdi, [rip+main]
    call [rip+libc_start]
    ud2

main:
    push rbx
    push r12
    push r13
    push r14
    push r15
    sub rsp, 224
    xor ebx, ebx
    lea r14, [rip+function_names]
    lea r15, [rip+functions]
resolve:
    xor edi, edi
    mov rsi, r14
    call [rip+dlsym_slot]
    test rax, rax
    jz failed
    mov [r15], rax
    add r15, 8
next_name:
    cmp byte ptr [r14], 0
    lea r14, [r14+1]
    jne next_name
    cmp byte ptr [r14], 0
    jne resolve
    lea rdi, [rip+functions]
    mov esi, 4096
    mov edx, 1
    mov eax, 10
    syscall
    test rax, rax
    js failed
    lea rdi, [rip+display_name]
    xcall 14
    test rax, rax
    jz failed
    cmp byte ptr [rax], ':'
    jne failed
    mov rdi, rax
    xcall 0
    test rax, rax
    jz failed
    mov rbx, rax
    mov rdi, rbx
    xcall 1
    mov rsi, rax
    mov rdi, rbx
    mov edx, 32
    mov ecx, 32
    mov r8d, 200
    mov r9d, 192
    xor eax, eax
    mov [rsp], rax
    mov [rsp+8], rax
    mov qword ptr [rsp+16], 0xf5f5f5
    xcall 2
    test rax, rax
    jz failed
    mov r12, rax
    mov rdi, rbx
    mov rsi, r12
    lea rdx, [rip+title]
    xcall 3
    mov rdi, rbx
    mov rsi, r12
    mov edx, 0x28004
    xcall 4
    mov rdi, rbx
    lea rsi, [rip+close_name]
    xor edx, edx
    xcall 5
    mov [rsp+24], rax
    mov rdi, rbx
    mov rsi, r12
    lea rdx, [rsp+24]
    mov ecx, 1
    xcall 6
    test eax, eax
    jz failed
    mov rdi, rbx
    mov rsi, r12
    xor edx, edx
    xor ecx, ecx
    xcall 7
    test rax, rax
    jz failed
    mov r13, rax
    mov rdi, rbx
    mov rsi, r12
    xcall 8
    xor r15d, r15d
event_loop:
    mov rdi, rbx
    lea rsi, [rsp+32]
    xcall 9
    mov eax, [rsp+32]
    cmp eax, 12
    je draw
    cmp eax, 4
    je click
    cmp eax, 17
    je close_display
    cmp eax, 33
    jne event_loop
    cmp dword ptr [rsp+80], 32
    jne event_loop
    mov rax, [rsp+88]
    cmp rax, [rsp+24]
    jne event_loop
    mov rdi, rbx
    mov rsi, r12
    xcall 12
close_display:
    mov rdi, rbx
    xcall 13
    xor eax, eax
    add rsp, 224
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    ret
click:
    mov eax, r15d
linux_toggle_call:
    call toggle
    mov r15d, eax
draw:
    lea rcx, [rip+x11_rect]
    imul edx, r15d, LIFT
    lea r8, [rip+panes]
    xor r9d, r9d
linux_draw_call:
    call draw_core
    jmp event_loop

// Display, window and GC stay in the nonvolatile RBX, R12 and R13.
x11_rect:
    sub rsp, 24
    mov [rsp+8], r8
    test edx, edx
    js fill_rect
    mov rdi, rbx
    mov rsi, r13
    xcall 10
fill_rect:
    mov rdi, rbx
    mov rsi, r12
    mov rdx, r13
    mov r10, [rsp+8]
    mov ecx, [r10]
    mov r8d, [r10+4]
    mov r9d, [r10+8]
    sub r9d, ecx
    mov eax, [r10+12]
    sub eax, r8d
    mov [rsp], rax
    xcall 11
    add rsp, 24
    ret

failed:
    mov eax, 1
    mov edi, 2
    lea rsi, [rip+error_message]
    mov edx, OFFSET error_size
    syscall
    mov eax, 231
    mov edi, 1
    syscall
    ud2

function_names:
    .asciz "XOpenDisplay"
    .asciz "XDefaultRootWindow"
    .asciz "XCreateSimpleWindow"
    .asciz "XStoreName"
    .asciz "XSelectInput"
    .asciz "XInternAtom"
    .asciz "XSetWMProtocols"
    .asciz "XCreateGC"
    .asciz "XMapWindow"
    .asciz "XNextEvent"
    .asciz "XSetForeground"
    .asciz "XFillRectangle"
    .asciz "XDestroyWindow"
    .asciz "XCloseDisplay"
    .asciz "getenv"
    .byte 0
display_name: .asciz "DISPLAY"
title: .asciz "Linux - click the penguin"
close_name: .asciz "WM_DELETE_WINDOW"
error_message: .ascii "X11 setup failed.\n"
error_end:
.set error_size, error_end-error_message
.section .note.GNU-stack,"",@progbits
