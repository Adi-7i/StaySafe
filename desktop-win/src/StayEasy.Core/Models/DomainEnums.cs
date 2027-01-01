using System.Text.Json.Serialization;

namespace StayEasy.Core.Models;

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum StaffRole
{
    [JsonStringEnumMemberName("receptionist")] Receptionist,
    [JsonStringEnumMemberName("manager")] Manager,
    [JsonStringEnumMemberName("admin")] Admin
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum OperationalState
{
    [JsonStringEnumMemberName("ready")] Ready,
    [JsonStringEnumMemberName("cleaning")] Cleaning,
    [JsonStringEnumMemberName("maintenance")] Maintenance
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum GuestIdType
{
    [JsonStringEnumMemberName("passport")] Passport,
    [JsonStringEnumMemberName("national_id")] NationalId,
    [JsonStringEnumMemberName("driving_license")] DrivingLicense,
    [JsonStringEnumMemberName("voter_id")] VoterId,
    [JsonStringEnumMemberName("other")] Other
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum BookingSource
{
    [JsonStringEnumMemberName("advance")] Advance,
    [JsonStringEnumMemberName("walk_in")] WalkIn
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum BookingStatus
{
    [JsonStringEnumMemberName("pending")] Pending,
    [JsonStringEnumMemberName("confirmed")] Confirmed,
    [JsonStringEnumMemberName("checked_in")] CheckedIn,
    [JsonStringEnumMemberName("checked_out")] CheckedOut,
    [JsonStringEnumMemberName("cancelled")] Cancelled,
    [JsonStringEnumMemberName("no_show")] NoShow
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum AllocationStatus
{
    [JsonStringEnumMemberName("reserved")] Reserved,
    [JsonStringEnumMemberName("occupied")] Occupied,
    [JsonStringEnumMemberName("released")] Released,
    [JsonStringEnumMemberName("cancelled")] Cancelled
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum StayStatus
{
    [JsonStringEnumMemberName("active")] Active,
    [JsonStringEnumMemberName("completed")] Completed
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum PaymentType
{
    [JsonStringEnumMemberName("payment")] Payment,
    [JsonStringEnumMemberName("refund")] Refund,
    [JsonStringEnumMemberName("reversal")] Reversal
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum PaymentMethod
{
    [JsonStringEnumMemberName("cash")] Cash,
    [JsonStringEnumMemberName("upi")] Upi,
    [JsonStringEnumMemberName("card")] Card
}

[JsonConverter(typeof(JsonStringEnumConverter))]
public enum PaymentStatus
{
    [JsonStringEnumMemberName("recorded")] Recorded
}

public enum AppThemeMode
{
    Light,
    Dark,
    System
}
