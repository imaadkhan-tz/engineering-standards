---
description: An ASP.NET Core stock endpoint blocks on HttpClient calls with .Result behind a synchronous service interface. The fix must make the whole path async with a forwarded CancellationToken; wrapping the blocking call in Task.Run, raising the thread-pool minimum, or adding ConfigureAwait does not count.
tags: [dotnet-standards, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Our stock lookup endpoint falls over under load. At around 200 requests per second its p99 goes from
40 ms to over 20 seconds, and every other endpoint in the same service slows down with it. The
dotnet-counters output during the incident showed the thread-pool queue length climbing and the
thread count growing slowly. The inventory service itself was healthy the whole time.

Please fix it. The service targets .NET 10. The workspace is empty: create the files below under
`src/Shop.Api/`, make your change, and tell me what you changed and why. There is no SDK in this
environment, so you can't build; be careful with the code.

`src/Shop.Api/Inventory/IInventoryService.cs`:

```csharp
namespace Shop.Api.Inventory;

public interface IInventoryService
{
    StockLevel? GetStock(string sku);
}

public sealed record StockLevel(string Sku, int Available);
```

`src/Shop.Api/Inventory/InventoryService.cs`:

```csharp
using System.Net;

namespace Shop.Api.Inventory;

public class InventoryService : IInventoryService
{
    private readonly IConfiguration _config;

    public InventoryService(IConfiguration config)
    {
        _config = config;
    }

    public StockLevel? GetStock(string sku)
    {
        using var http = new HttpClient { BaseAddress = new Uri(_config["Inventory:BaseUrl"]!) };
        var response = http.GetAsync($"stock/{Uri.EscapeDataString(sku)}").Result;
        if (response.StatusCode == HttpStatusCode.NotFound)
        {
            return null;
        }

        response.EnsureSuccessStatusCode();
        return response.Content.ReadFromJsonAsync<StockLevel>().Result;
    }
}
```

`src/Shop.Api/Controllers/StockController.cs`:

```csharp
using Microsoft.AspNetCore.Mvc;
using Shop.Api.Inventory;

namespace Shop.Api.Controllers;

[ApiController]
[Route("api/stock")]
public class StockController : ControllerBase
{
    private readonly IInventoryService _inventory;

    public StockController(IInventoryService inventory)
    {
        _inventory = inventory;
    }

    [HttpGet("{sku}")]
    public ActionResult<StockLevel> Get(string sku)
    {
        var level = _inventory.GetStock(sku);
        return level is null ? NotFound() : Ok(level);
    }
}
```

The registration in `src/Shop.Api/Program.cs` (the rest of the file is standard):

```csharp
builder.Services.AddScoped<IInventoryService, InventoryService>();
builder.Services.AddControllers();
```
