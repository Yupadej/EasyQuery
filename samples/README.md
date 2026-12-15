# Sample data

Files for trying out uploads by hand. Upload them with **POST /api/uploads** at
<http://localhost:8000/docs> (leave `table_name` empty).

| File | What it is | Becomes |
| --- | --- | --- |
| `sales.csv` | 41,857 clothing-store order lines (2024 to 2026) | Table `sales` in the `uploads` connection |
| `chinook.sqlite` | The public [Chinook](https://github.com/lerocha/chinook-database) music store database, 11 tables | A connection named `chinook` |

## Questions with known answers

| Connection | Question | Answer |
| --- | --- | --- |
| `uploads` | How many units of Nike were sold? | 4777 |
| `uploads` | Which brand has the most orders? | Calvin Klein (5919) |
| `uploads` | How many orders were returned? | 3100 |
| `uploads` | How many orders were cancelled? | 2425 |
| `chinook` | How many tracks are there? | 3503 |
| `chinook` | How many artists are there? | 275 |
| `chinook` | Which artist has the most albums? | Iron Maiden (21) |
