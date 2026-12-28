; thread 0 pushes into its own outbox forever: after 16 bytes PUSH must block
        ldi   r0, 7
loop:   push  r0
        jmp   loop
