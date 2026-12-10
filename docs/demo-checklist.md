# Evaluation demo checklist

Rehearse this once, on the real demo network, before the evaluation.

## Before the session

- [ ] Laptop: run `python server.py`, and allow Python through the firewall.
- [ ] Windows often marks a phone hotspot as a **Public** network, and a "Private networks only" firewall rule then blocks every phone. In Wi-Fi settings, set the hotspot network to **Private** (or allow Python on Public networks too).
- [ ] Note the laptop's IP. Phones and laptop are on the **same Wi-Fi**.
- [ ] Check that the network doesn't block devices from reaching each other (client isolation, common on hotspots and campus Wi-Fi): a phone must be able to open `http://<laptop-ip>:8000/`.
- [ ] Set phone auto-lock to 10 min, keep them charged, and log in on 4 phones beforehand (accounts `a`, `b`, `c`, `d`). Use **lower-case** user and group names everywhere: names are case-sensitive, so `#Study` and `#study` are two different groups.
- [ ] Laptop browser: `http://<laptop-ip>:8000/stats.html` open on the second screen.
- [ ] Terminal ready: `python client.py <laptop-ip> --protocol tcp`.
- [ ] **Don't delete `chat.db`** before the demo: it also holds the accounts. If you must start clean, press **Log out** on every phone and browser first, then stop the server, delete `chat.db*`, start it again and create the accounts again. (The web client also notices a reset by itself and reloads, but logging out first is the safe path.)

## Live demo, in rubric order

1. **Live and bi-directional:**
   - A→B, B→C, C→D, D→A as direct messages (`Message a user`). Each phone sees only its own messages.
   - Then an A↔B back-and-forth without reloading.
2. **Encapsulation:** send this exact text and show it arrives identical on another phone and on the TCP terminal:
   `مرحبا "quoted" {braces} a|b back\slash \n \t` plus a second line and an emoji.
3. **Rapid and simultaneous sends:** two phones type and send at the same moment. Then send 10 quick messages from one phone. Nothing is missing, nothing is duplicated, and the order is kept.
4. **New device mid-chat:** log in as A in the laptop browser. The full history appears.
5. **Graceful close:**
   - Close a phone's tab. The stats page connection count drops at once.
   - Put a phone in airplane mode. The count drops within about 10 s (WebSocket ping every 5 s; TCP keepalive).
6. **Offline sync (no loss):**
   - Phone B in airplane mode. Others send 3 messages, and B also sends 1 while offline ("1 waiting to send").
   - Turn airplane mode off. Everything syncs without a refresh, once, in order.
7. **Two protocols:** the TCP terminal and the phones chat in `#general` together. Then repeat send, receive and reconnect for TCP: **stop and restart the server**. `client.py` prints "Connection lost", retries (0.5 s → 5 s), then "Connection restored", and a message typed while it was down arrives once. (Don't use airplane mode on the `client.py` laptop for longer than ~10 s: the terminal client has no keepalive of its own, so it only notices the drop when you type something.)
8. **Server restart (persistence):** stop and restart `server.py`. Phones reconnect by themselves, and history and accounts are still there.
9. **Extra features:**
   - **Accounts:** register a new user. Show that a wrong password is rejected, and show the hashed password in the DB.
   - **Groups:** create `#study` with 3 members. A non-member sees nothing. A member who was offline gets the missed group messages exactly once.
10. **Metrics:** point at the stats page (connections per protocol, msgs/s, bytes/s) while sending.

## If something goes wrong

- A phone can't load the page: check the IP, check it's on the same Wi-Fi, check the firewall. Try the laptop's own browser first.
- The page loads but stays "Connecting": the WebSocket port 8765 is blocked by the firewall.
- Use the "Server address" box on the login screen to type `ws://<laptop-ip>:8765` by hand.
