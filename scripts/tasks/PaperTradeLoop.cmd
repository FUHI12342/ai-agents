@echo off
cd /d C:\_dev\repos\ai-agents
python -m trader.scripts.paper_trade_loop --interval 6h --strategy regime_ensemble --once
