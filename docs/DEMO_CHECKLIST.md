# Relay demo checklist

Before the slot, confirm all four students can open the GitHub repo and explain their work. Give Hana Aly access to the repo and include both the README and design PDF. The V1 rubric does not require a printed copy.

## Rehearse on the actual setup

- Charge the laptop and four phones. Set auto-lock on each phone to at least 10 minutes.
- Install Python and dependencies before switching to the demo hotspot. Start the server and open its dashboard on the laptop.
- Join the same hotspot from all four phones. Scan or type the join URL, check the dashboard counts four connections, then close and rejoin one phone. Use a LAN address reachable by the phones if a VPN or second adapter causes the QR code to advertise a different address.
- Test both JSON and Binary separately through send, receive, and airplane-mode catch-up. Test mixed-protocol chat too.
- Register an account, reject a wrong password, log in again, then log in on another device to check full history. Restart the server with the same database and verify that acknowledged direct and group messages survive.
- Turn on airplane mode for one phone and check that its count drops in about 10 seconds. Check that the other phones can still exchange messages. Bring the phone back without refreshing and confirm all missed messages appear once.

## Five-minute demo

| Time | Lead | Show |
|---|---|---|
| 0:00 | Yasser | Four connected phones, close and rejoin one, then send around the circle. Keep one phone idle while two others chat and a laptop browser joins. |
| 0:55 | Omar Ibrahim | Send simultaneously from two phones. Compare JSON and Binary. Paste Arabic, quotes, braces, pipe, backslash, literal `\n` and `\t`, and actual newlines. Check separate conversations and numbered delivery. |
| 1:55 | Ahmed | Register, try a wrong password, log in, and show the same history from another device. Create a group of at least three members and send to it. |
| 2:55 | Omar Kamal | Drop one group member into airplane mode. Send three numbered DMs and group messages. Highlight the dashboard count and traffic rate while the other phones keep chatting. Restore the network and verify both chat logs have each missed message once. |
| 4:15 | Ahmed and Yasser | Restart the server with the same database and show that history is preserved. Use the remaining time for any specific rubric step the TA requests. |

If a phone cannot reach the app, check hotspot client isolation, the join address, and Windows Firewall access for Python on the demo network. If port 8080 is in use, stop the extra copy or run `python -m server.main --port 8081`.

