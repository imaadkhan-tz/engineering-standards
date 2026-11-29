// Starter architecture tests: boundaries and tenancy encoded as tests that fail the build, not as prose.
// Rationale and more rules: skills/dotnet-standards/references/architecture-tests.md (NET-15, NET-21).
//
// Test project packages (central versions in Directory.Packages.props):
//   xunit.v3.mtp-v2, TngTech.ArchUnitNET.xUnitV3, plus a project reference to every assembly in SolutionMap.
//
// Edit only the SolutionMap class. Each test states the invariant it protects; delete a test only
// when the invariant does not exist in your system (for example, a single-tenant service has no tenant filter test).

using System.Reflection;
using System.Runtime.CompilerServices;
using ArchUnitNET.Domain;
using ArchUnitNET.xUnitV3;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata;
using Shop.Domain;
using Shop.Domain.Orders;
using Shop.Infrastructure;
using Xunit;
using static ArchUnitNET.Fluent.ArchRuleDefinition;
using ArchAssembly = System.Reflection.Assembly;

namespace Shop.ArchitectureTests;

/// <summary>The one place to describe your solution. Everything below reads from here.</summary>
internal static class SolutionMap
{
    public static readonly ArchAssembly Domain = typeof(Order).Assembly;
    public static readonly ArchAssembly Infrastructure = typeof(ShopDbContext).Assembly;
    public static readonly ArchAssembly Api = typeof(Program).Assembly;
    public static readonly ArchAssembly[] All = [Domain, Infrastructure, Api];

    /// <summary>Assembly-name prefixes the domain must never reference.</summary>
    public static readonly string[] ForbiddenInDomain =
    [
        "Microsoft.EntityFrameworkCore",
        "Microsoft.AspNetCore",
        "Npgsql",
        "Microsoft.Data.SqlClient",
        "Azure.",
        "AWSSDK.",
    ];

    /// <summary>
    /// Root namespaces of the bounded contexts. A context may use another context's ".Contracts"
    /// namespace (its published events and DTOs) and nothing else of it.
    /// </summary>
    public static readonly string[] BoundedContexts =
    [
        "Shop.Domain.Orders",
        "Shop.Domain.Billing",
    ];

    /// <summary>Entities that are deliberately global (reference data shared by all tenants). Keep this short.</summary>
    public static readonly Type[] GlobalEntities = [];

    public const string TenantIdProperty = nameof(ITenantOwned.TenantId);

    /// <summary>Name of the tenant query filter (EF Core 10 named filters: HasQueryFilter("Tenant", ...)).</summary>
    public const string TenantFilterName = "Tenant";
    public static readonly Type IntegrationEventMarker = typeof(IIntegrationEvent);

    /// <summary>
    /// Builds the EF Core model without a database: model building never opens a connection.
    /// Construct the context the way production does, with a stand-in for per-request state.
    /// </summary>
    public static DbContext CreateDbContextForModel() =>
        new ShopDbContext(
            new DbContextOptionsBuilder<ShopDbContext>().UseNpgsql("Host=model-only").Options,
            new FixedTenant(Guid.Empty));

    private sealed class FixedTenant(Guid tenantId) : ITenantContext
    {
        public Guid TenantId { get; } = tenantId;
    }
}

public sealed class LayeringTests
{
    private static readonly Architecture Architecture =
        new ArchUnitNET.Loader.ArchLoader().LoadAssemblies(SolutionMap.All).Build();

    [Fact]
    public void Domain_references_no_infrastructure_packages()
    {
        // Compiled references only list assemblies the code actually uses, so this catches real coupling.
        var offending = SolutionMap.Domain.GetReferencedAssemblies()
            .Select(a => a.Name ?? string.Empty)
            .Where(name => SolutionMap.ForbiddenInDomain.Any(prefix => name.StartsWith(prefix, StringComparison.Ordinal)))
            .ToList();

        Assert.True(offending.Count == 0, $"Domain references infrastructure assemblies: {string.Join(", ", offending)}");
    }

    [Fact]
    public void Domain_does_not_depend_on_infrastructure_or_api_types()
    {
        IObjectProvider<IType> domain = Types().That().ResideInAssembly(SolutionMap.Domain).As("Domain");
        IObjectProvider<IType> outer = Types().That().ResideInAssembly(SolutionMap.Infrastructure)
            .Or().ResideInAssembly(SolutionMap.Api).As("Infrastructure and API");

        Types().That().Are(domain).Should().NotDependOnAny(outer)
            .Because("the domain is the stable core; outer layers depend on it, never the reverse")
            .Check(Architecture);
    }

    public static TheoryData<string, string> ContextPairs()
    {
        var pairs = new TheoryData<string, string>();
        foreach (var from in SolutionMap.BoundedContexts)
        {
            foreach (var to in SolutionMap.BoundedContexts.Where(c => c != from))
            {
                pairs.Add(from, to);
            }
        }

        return pairs;
    }

    [Theory]
    [MemberData(nameof(ContextPairs))]
    public void Bounded_contexts_use_each_other_only_through_contracts(string from, string to)
    {
        IObjectProvider<IType> source = Types().That().ResideInNamespaceMatching(NamespaceAndChildren(from)).As(from);
        IObjectProvider<IType> internals = Types().That().ResideInNamespaceMatching(NamespaceAndChildren(to))
            .And().DoNotResideInNamespaceMatching(NamespaceAndChildren(to + ".Contracts"))
            .As($"{to} internals");

        Types().That().Are(source).Should().NotDependOnAny(internals)
            .Because($"{from} may use only {to}.Contracts")
            .Check(Architecture);
    }

    private static string NamespaceAndChildren(string ns) => $"^{ns.Replace(".", "\\.", StringComparison.Ordinal)}(\\..+)?$";
}

public sealed class TenancyTests
{
    private static readonly IReadOnlyList<IEntityType> Entities = LoadEntities();

    [Fact]
    public void Every_tenant_scoped_entity_has_a_tenant_query_filter()
    {
        // This proves the filter is declared, not that it restricts rows: the two-tenant behavioural
        // test (NET-15) proves that. Filters live on the root of an inheritance hierarchy only, so
        // derived entity types are skipped; they inherit the root's filter.
        var missing = Entities
            .Where(e => e.BaseType is null)
            .Where(e => e.FindProperty(SolutionMap.TenantIdProperty) is not null)
            .Where(e => !e.GetDeclaredQueryFilters().Any(f =>
                f.Key == SolutionMap.TenantFilterName && f.Expression is not null))
            .Select(e => e.ClrType.Name)
            .ToList();

        Assert.True(missing.Count == 0, $"Entities with a tenant column but no tenant query filter: {string.Join(", ", missing)}");
    }

    [Fact]
    public void Every_entity_is_tenant_scoped_or_explicitly_global()
    {
        // Fails closed: a new entity without a tenant column must be added to GlobalEntities on purpose.
        var unscoped = Entities
            .Where(e => e.FindProperty(SolutionMap.TenantIdProperty) is null)
            .Where(e => !SolutionMap.GlobalEntities.Contains(e.ClrType))
            .Select(e => e.ClrType.Name)
            .ToList();

        Assert.True(unscoped.Count == 0, $"Entities with no tenant column that are not listed as global: {string.Join(", ", unscoped)}");
    }

    [Fact]
    public void Every_integration_event_carries_the_tenant_id()
    {
        // Checks for a public instance property, not just the interface: an explicit interface
        // implementation satisfies the compiler but System.Text.Json does not serialize it, so the
        // tenant id never reaches the consumer.
        var missing = SolutionMap.All
            .SelectMany(a => a.GetTypes())
            .Where(t => t is { IsAbstract: false, IsInterface: false } && SolutionMap.IntegrationEventMarker.IsAssignableFrom(t))
            .Where(t => t.GetProperty(SolutionMap.TenantIdProperty, BindingFlags.Public | BindingFlags.Instance) is null)
            .Select(t => t.FullName)
            .ToList();

        Assert.True(missing.Count == 0, $"Integration events without {SolutionMap.TenantIdProperty}: {string.Join(", ", missing)}");
    }

    private static List<IEntityType> LoadEntities()
    {
        using var context = SolutionMap.CreateDbContextForModel();
        return context.Model.GetEntityTypes().Where(e => !e.IsOwned()).ToList();
    }
}

public sealed class NamingTests
{
    [Fact]
    public void Namespaces_match_assembly_names()
    {
        var mismatched = SolutionMap.All
            .SelectMany(a => a.GetTypes().Select(t => (Assembly: a.GetName().Name!, Type: t)))
            .Where(x => !IsGenerated(x.Type))
            .Where(x => x.Type.Namespace is not null
                && x.Type.Namespace != x.Assembly
                && !x.Type.Namespace.StartsWith(x.Assembly + ".", StringComparison.Ordinal))
            .Select(x => $"{x.Type.FullName} (in {x.Assembly})")
            .ToList();

        Assert.True(mismatched.Count == 0, $"Types whose namespace does not match their assembly: {string.Join(", ", mismatched)}");
    }

    // Compiler- and source-generator-emitted types live in framework namespaces by design.
    private static bool IsGenerated(Type type) =>
        type.IsDefined(typeof(CompilerGeneratedAttribute), inherit: false)
        || type.Namespace is { } ns && (ns.StartsWith("Microsoft.", StringComparison.Ordinal) || ns.StartsWith("System.", StringComparison.Ordinal));
}
